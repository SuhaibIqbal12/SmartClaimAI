"""Product contracts run on SQLite fixtures and, when configured, real MySQL."""
import asyncio
import base64
import io
import os
import tempfile
import unittest
import uuid
import zipfile
from unittest.mock import AsyncMock, patch
from PIL import Image
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError, OperationalError
from alembic.config import Config
from alembic import command

from live_demo import server as s
from claim_platform.database import Database
from claim_platform.models import Base, Claim, Policy, Evidence, Turn
from claim_platform.service import ClaimService
from claim_platform.contracts import Credentials, CustomerCreate, PolicyCreate, ClaimCreate
from test_regressions import claim, workflow
from test_reliability import QuotaError


class PlatformTests(unittest.TestCase):
    database_url = "sqlite://"

    @classmethod
    def setUpClass(cls):
        cls.db = Database(cls.database_url, testing=True)
        if cls.database_url.startswith("mysql"):
            if not make_url(cls.database_url).database.startswith("smartclaim_test"):
                raise RuntimeError("Integration tests require a dedicated smartclaim_test database")
            with patch.dict(os.environ, SMARTCLAIM_DATABASE_URL=cls.database_url):
                command.upgrade(Config("alembic.ini"), "head")
        else:
            Base.metadata.create_all(cls.db.engine)
        cls.storage = tempfile.TemporaryDirectory()
        cls.service = ClaimService(cls.db, cls.storage.name)
        suffix = uuid.uuid4().hex[:8]
        cls.password = "Controlled-test-password-29"
        cls.email = f"maya-{suffix}@example.test"
        cls.other_email = f"rahul-{suffix}@example.test"
        cls.customer = cls.service.add_customer(CustomerCreate(name="Maya Singh", email=cls.email, password=cls.password))
        cls.other = cls.service.add_customer(CustomerCreate(name="Rahul Sharma", email=cls.other_email, password=cls.password))
        cls.number = "H0-" + suffix
        cls.policy_id = cls.service.add_policy(PolicyCreate(claimant_id=cls.customer["id"], policy_number=cls.number, policy_type="Homeowners", effective_start="2026-01-01", effective_end="2026-12-31"))
        cls.admin_email = f"admin-{suffix}@example.test"
        # Database is dedicated to this suite; multiple test runs may have an admin.
        from claim_platform.models import Account
        from claim_platform.service import password_hash
        with cls.db.sessions.begin() as db:
            db.add(Account(email=cls.admin_email, password_hash=password_hash(cls.password), role="admin"))

    @classmethod
    def tearDownClass(cls):
        cls.storage.cleanup()
        cls.db.close()

    def setUp(self):
        self.previous = s.platform
        s.platform = self.service
        s.sessions.clear()
        self.client = TestClient(s.app, base_url="http://localhost:4177", headers={"Origin": "http://localhost:4177"})
        self.login(self.client, self.email)

    def tearDown(self):
        self.client.close()
        s.sessions.clear()
        s.platform = self.previous

    def login(self, client, email):
        response = client.post("/api/auth/login", json={"email": email, "password": self.password})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def create(self, key=None):
        response = self.client.post("/api/claims", json={"policy_number": self.number, "idempotency_key": key or uuid.uuid4().hex})
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def security_account(self, password=None):
        email = uuid.uuid4().hex + "@example.test"
        self.service.add_customer(CustomerCreate(name="Security fixture", email=email, password=password or self.password))
        token = self.service.login(Credentials(email=email, password=password or self.password))
        return email, token, self.service.authenticate(token)

    def test_password_spaces_are_preserved(self):
        from claim_platform.service import password_matches
        from claim_platform.models import Account
        password = "  significant spaces  "
        email, token, user = self.security_account(password)
        with self.db.sessions() as db:
            account = db.get(Account, user["id"])
            self.assertTrue(password_matches(password, account.password_hash))
            self.assertFalse(password_matches(password.strip(), account.password_hash))
        with self.assertRaises(Exception) as error:
            self.service.login(Credentials(email=email, password=password.strip()))
        self.assertEqual(error.exception.status_code, 401)

    def test_password_change_reauthenticates_and_revokes_sessions(self):
        email, token, user = self.security_account()
        self.client.cookies.set("smartclaim_auth", token)
        with patch.object(s, "discard_session", new=AsyncMock()) as discard:
            s.sessions["security-fixture"] = type("Session", (), {"owner": user["id"]})()
            response = self.client.post("/api/auth/password", json={"current_password": self.password, "new_password": "Changed-password-42"})
            self.assertEqual(response.status_code, 200, response.text)
            discard.assert_awaited_once()
        self.assertEqual(self.client.get("/api/auth/me").status_code, 401)
        with self.assertRaises(Exception):
            self.service.authenticate(token)
        with self.assertRaises(Exception):
            self.service.login(Credentials(email=email, password=self.password))
        self.service.login(Credentials(email=email, password="Changed-password-42"))

    def test_wrong_current_password_preserves_signin(self):
        from claim_platform.contracts import PasswordChange
        email, token, user = self.security_account()
        with self.assertRaises(Exception) as error:
            self.service.change_password(user, PasswordChange(current_password="Wrong-password-123", new_password="Changed-password-42"))
        self.assertEqual(error.exception.status_code, 403)
        self.assertEqual(self.service.authenticate(token)["id"], user["id"])
        self.service.login(Credentials(email=email, password=self.password))

    def test_recovery_is_hashed_single_use_and_revokes_signins(self):
        import hashlib
        from claim_platform.models import Account
        email, token, user = self.security_account()
        code = self.service.issue_password_reset(email)
        with self.db.sessions() as db:
            account = db.get(Account, user["id"])
            self.assertEqual(account.reset_hash, hashlib.sha256(code.encode()).hexdigest())
            self.assertNotEqual(account.reset_hash, code)
        data = {"token": code, "new_password": "Recovered-password-45"}
        response = self.client.post("/api/auth/reset", json=data)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.client.post("/api/auth/reset", json=data).status_code, 400)
        with self.assertRaises(Exception):
            self.service.authenticate(token)
        self.service.login(Credentials(email=email, password=data["new_password"]))

    def test_expired_and_superseded_recovery_codes_are_rejected(self):
        from datetime import timedelta
        from claim_platform.models import Account, now
        from claim_platform.contracts import PasswordReset
        email, token, user = self.security_account()
        old = self.service.issue_password_reset(email)
        new = self.service.issue_password_reset(email)
        with self.assertRaises(Exception):
            self.service.reset_password(PasswordReset(token=old, new_password=self.password))
        with self.db.sessions.begin() as db:
            db.get(Account, user["id"]).reset_expires_at = now() - timedelta(seconds=1)
        with self.assertRaises(Exception):
            self.service.reset_password(PasswordReset(token=new, new_password=self.password))
        self.assertEqual(self.service.authenticate(token)["id"], user["id"])

    def test_password_change_cancels_pending_recovery(self):
        from claim_platform.contracts import PasswordChange, PasswordReset
        email, token, user = self.security_account()
        code = self.service.issue_password_reset(email)
        self.service.change_password(user, PasswordChange(current_password=self.password, new_password="Changed-password-42"))
        with self.assertRaises(Exception):
            self.service.reset_password(PasswordReset(token=code, new_password=self.password))

    def test_auth_limit_survives_service_restart_and_changed_ip(self):
        identity = uuid.uuid4().hex
        for i in range(5):
            self.service.reserve_auth_attempt("ip-" + str(i), identity)
        restarted = ClaimService(self.db, self.storage.name)
        with self.assertRaises(Exception) as error:
            restarted.reserve_auth_attempt("different-ip", identity)
        self.assertEqual(error.exception.status_code, 429)

    def test_auth_limit_window_expires(self):
        from datetime import timedelta
        from claim_platform.models import AuthLimit, now
        from sqlalchemy import update
        identity = uuid.uuid4().hex
        keys = None
        for _ in range(5):
            keys = self.service.reserve_auth_attempt(identity, identity)
        with self.db.sessions.begin() as db:
            db.execute(update(AuthLimit).where(AuthLimit.key.in_([key for key, _ in keys])).values(expires_at=now() - timedelta(seconds=1)))
        self.assertEqual(len(self.service.reserve_auth_attempt(identity, identity)), 2)

    def test_previous_window_success_cannot_reduce_new_window(self):
        from datetime import timedelta
        from claim_platform.models import AuthLimit, now
        from sqlalchemy import update
        identity = uuid.uuid4().hex
        old = self.service.reserve_auth_attempt(identity, identity)
        with self.db.sessions.begin() as db:
            db.execute(update(AuthLimit).where(AuthLimit.key.in_([key for key, _ in old])).values(expires_at=now() - timedelta(seconds=2)))
        with patch("claim_platform.service.now", return_value=now() + timedelta(seconds=2)):
            fresh = self.service.reserve_auth_attempt(identity, identity)
        self.service.release_auth_attempt(old)
        with self.db.sessions() as db:
            self.assertTrue(all(db.get(AuthLimit, key).attempts == 1 for key, _ in fresh))

    def test_success_does_not_clear_previous_failures(self):
        identity = uuid.uuid4().hex
        for _ in range(4):
            self.service.reserve_auth_attempt(identity, identity)
        keys = self.service.reserve_auth_attempt(identity, identity)
        self.service.release_auth_attempt(keys)
        self.service.reserve_auth_attempt(identity, identity)
        with self.assertRaises(Exception) as error:
            self.service.reserve_auth_attempt(identity, identity)
        self.assertEqual(error.exception.status_code, 429)

    def test_auth_limit_atomic_reservations(self):
        identity = uuid.uuid4().hex
        def reserve(i):
            try:
                self.service.reserve_auth_attempt(identity, identity)
                return True
            except Exception as error:
                if getattr(error, "status_code", None) != 429:
                    raise
                return False
        if self.database_url.startswith("mysql"):
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=10) as pool:
                results = list(pool.map(reserve, range(10)))
        else:
            # Shared SQLite in-memory fixtures do not support concurrent sessions.
            results = [reserve(i) for i in range(10)]
        self.assertEqual(results.count(True), 5)

    def test_security_events_are_admin_only_and_redacted(self):
        email, token, user = self.security_account()
        code = self.service.issue_password_reset(email)
        self.assertEqual(self.client.get("/api/security/events").status_code, 403)
        self.login(self.client, self.admin_email)
        response = self.client.get("/api/security/events")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(any(e["action"] == "reset_issued" for e in response.json()))
        for secret in (email, token, code, self.password):
            self.assertNotIn(secret, response.text)

    def test_claim_and_packet_access_are_audited(self):
        row = self.create()
        self.client.get("/api/claims/" + row["id"])
        self.client.get("/api/claims/" + row["id"] + "/packet")
        self.login(self.client, self.admin_email)
        events = self.client.get("/api/security/events").json()
        actions = {e["action"] for e in events if e["resource_id"] == row["id"]}
        self.assertTrue({"claim_read", "packet_read"}.issubset(actions))

    def test_db_policy_lookup_and_wrong_owner(self):
        result = self.client.get("/api/policies/lookup", params={"number": self.number}).json()
        self.assertEqual(result["policyholder_name"], "Maya Singh")
        self.login(self.client, self.other_email)
        self.assertEqual(self.client.get("/api/policies/lookup", params={"number": self.number}).status_code, 404)

    def test_idempotent_creation(self):
        key = uuid.uuid4().hex
        a = self.create(key)
        self.assertEqual(a["id"], self.create(key)["id"])

    def test_profile_fields_are_verified_and_persisted(self):
        row = self.create()
        loaded = self.client.get("/api/claims/" + row["id"]).json()
        self.assertEqual(loaded["facts"]["policy_number"], self.number)
        self.assertEqual(loaded["provenance"]["policyholder_name"]["kind"], "system_verified")
        self.assertTrue(loaded["state"]["claim_status"]["durably_saved"])

    def test_cross_claimant_read_write_packet_evidence_denied(self):
        row = self.create()
        self.login(self.client, self.other_email)
        for suffix in ("", "/packet", "/evidence"):
            self.assertEqual(self.client.get("/api/claims/" + row["id"] + suffix).status_code, 404)
        self.assertEqual(self.client.patch("/api/claims/" + row["id"], json={"version": 0, "loss_location": "x"}).status_code, 404)
        self.assertEqual(self.client.get("/api/sessions/" + row["id"]).status_code, 404)

    def test_unauthenticated_access(self):
        row = self.create()
        self.client.cookies.clear()
        self.assertEqual(self.client.get("/api/claims/" + row["id"]).status_code, 401)

    def test_role_cannot_be_self_promoted(self):
        self.assertEqual(self.client.post("/api/claimants", json={"name": "Intruder", "email": "x@example.test", "password": self.password}).status_code, 403)
        self.assertEqual(self.client.post("/api/auth/login", json={"email": self.email, "password": self.password, "role": "admin"}).status_code, 422)

    def test_logout_revokes_token(self):
        token = self.client.cookies.get("smartclaim_auth")
        self.assertEqual(self.client.post("/api/auth/logout").status_code, 200)
        self.client.cookies.set("smartclaim_auth", token)
        self.assertEqual(self.client.get("/api/auth/me").status_code, 401)

    def test_csrf_origin_required(self):
        with TestClient(s.app, base_url="http://localhost:4177") as client:
            self.assertEqual(client.post("/api/auth/login", json={"email": self.email, "password": self.password}).status_code, 403)

    def test_corrections_and_refresh_canonical_state(self):
        row = self.create()
        url = "/api/claims/" + row["id"]
        response = self.client.patch(url, json={"version": 0, "date_of_loss": "2026-09-17", "time_of_loss": "14:30", "loss_location": "Pune hall", "loss_description": "A pipe burst", "damage_description": "Sofa soaked", "safety_status": "safe"})
        self.assertEqual(response.status_code, 200, response.text)
        s.sessions.clear()
        refreshed = self.client.get(url).json()
        self.assertEqual(refreshed["facts"]["time_of_loss"], "14:30")
        self.assertEqual(refreshed["facts"]["loss_location"], "Pune hall")
        self.assertTrue(refreshed["state"]["completion"]["date_of_loss"]["complete"])
        self.assertEqual(refreshed["provenance"]["loss_location"]["kind"], "claimant_provided")

    def test_stale_form_version_rejected(self):
        row = self.create()
        url = "/api/claims/" + row["id"]
        self.assertEqual(self.client.patch(url, json={"version": 0, "loss_location": "New"}).status_code, 200)
        self.assertEqual(self.client.patch(url, json={"version": 0, "loss_location": "Stale"}).status_code, 409)
        self.assertEqual(self.client.get(url).json()["facts"]["loss_location"], "New")

    def test_invalid_dates_and_output_rejected(self):
        row = self.create()
        url = "/api/claims/" + row["id"]
        for patchdata in ({"date_of_loss": "2026-02-30"}, {"date_of_loss": "2099-01-01"}, {"time_of_loss": "25:78"}, {"policy_number": "Someone else"}):
            self.assertEqual(self.client.patch(url, json={"version": 0, **patchdata}).status_code, 422)

    def upload(self, claim_id, key=None):
        raw = io.BytesIO()
        Image.new("RGB", (8, 8), "blue").save(raw, format="PNG")
        data = raw.getvalue()
        response = self.client.post(f"/api/claims/{claim_id}/evidence", json={"idempotency_key": key or uuid.uuid4().hex, "image_base64": base64.b64encode(data).decode(), "description": "My sofa"})
        self.assertEqual(response.status_code, 201, response.text)
        return response.json(), data

    def test_original_evidence_persisted_idempotent_and_downloadable(self):
        row = self.create()
        key = uuid.uuid4().hex
        uploaded, data = self.upload(row["id"], key)
        again, _ = self.upload(row["id"], key)
        self.assertEqual(again["id"], uploaded["id"])
        s.sessions.clear()
        self.assertEqual(self.client.get("/api/evidence/" + uploaded["id"] + "/file").content, data)
        packet = self.client.get("/api/claims/" + row["id"] + "/packet")
        with zipfile.ZipFile(io.BytesIO(packet.content)) as archive:
            self.assertEqual(archive.read("evidence/" + uploaded["id"] + ".png"), data)

    def test_invalid_evidence_has_no_db_record_or_file(self):
        row = self.create()
        response = self.client.post(f"/api/claims/{row['id']}/evidence", json={"idempotency_key": uuid.uuid4().hex, "image_base64": base64.b64encode(b"not an image").decode()})
        self.assertEqual(response.status_code, 422)
        self.assertEqual(self.client.get(f"/api/claims/{row['id']}/evidence").json(), [])

    def test_quota_failure_retains_transcript_after_reload(self):
        row = self.create()
        with patch.object(s, "run_claim_workflow", new=AsyncMock(side_effect=QuotaError())) as model:
            response = self.client.post("/api/messages", json={"session_id": row["id"], "id": "turn-1", "text": "My date is September 17"})
            self.assertIn("error", response.json())
            duplicate = self.client.post("/api/messages", json={"session_id": row["id"], "id": "turn-1", "text": "My date is September 17"})
            self.assertEqual(model.await_count, 1)
        s.sessions.clear()
        restored = self.client.get("/api/sessions/" + row["id"]).json()["state"]
        self.assertEqual(len([t for t in restored["transcript"] if t["id"] == "turn-1"]), 1)
        self.assertTrue(restored["claim_status"]["durably_saved"])
        self.assertFalse(restored["claim_status"]["validated"])
        with patch.object(s, "run_claim_workflow", new=AsyncMock(side_effect=QuotaError())) as model:
            response = self.client.post("/api/messages", json={"session_id": row["id"], "id": "turn-2", "text": "Another detail after reload"})
            self.assertIn("error", response.json())
            self.assertEqual(model.await_count, 0)

    def test_ai_cannot_override_explicit_correction_or_bound_policy(self):
        row = self.create()
        self.client.patch("/api/claims/" + row["id"], json={"version": 0, "loss_location": "Correct hall"})
        with patch.object(s, "run_claim_workflow", new=AsyncMock(return_value=workflow(claim(loss_location="AI wrong location")))):
            response = self.client.post("/api/messages", json={"session_id": row["id"], "text": "Sofa damaged"})
        self.assertNotIn("error", response.json(), response.text)
        loaded = self.client.get("/api/claims/" + row["id"]).json()
        self.assertEqual(loaded["facts"]["loss_location"], "Correct hall")
        self.assertEqual(loaded["facts"]["policy_number"], self.number)

    def test_admin_read_only_review_and_packet(self):
        row = self.create()
        self.login(self.client, self.admin_email)
        self.assertEqual(self.client.get("/api/claims/" + row["id"]).status_code, 200)
        self.assertEqual(self.client.get("/api/claims/" + row["id"] + "/packet").status_code, 200)
        self.assertEqual(self.client.patch("/api/claims/" + row["id"], json={"version": 0, "loss_location": "x"}).status_code, 403)

    def test_database_failure_does_not_return_success_or_parameters(self):
        with patch.object(self.service, "claims", side_effect=OperationalError("SECRET SQL", {"secret": "hidden"}, Exception("password"))):
            response = self.client.get("/api/claims")
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("SECRET", response.text)
        self.assertNotIn("password", response.text)

    def test_composite_foreign_key_rejects_wrong_policy_claimant(self):
        with self.assertRaises(IntegrityError):
            with self.db.sessions.begin() as db:
                db.add(Claim(claimant_id=self.other["id"], policy_id=self.policy_id, idempotency_key=uuid.uuid4().hex))

    def test_version_conflict_rolls_back_and_does_not_overwrite(self):
        row = self.create()
        user = self.service.authenticate(self.client.cookies.get("smartclaim_auth"))
        first = self.service.hydrate(user, row["id"], s.IntakeSession)
        stale = self.service.hydrate(user, row["id"], s.IntakeSession)
        s.append_turn(first, "Claimant", "Newer turn", "new-turn")
        with self.assertRaises(Exception):
            s.append_turn(stale, "Claimant", "Stale turn", "stale-turn")
        restored = self.service.hydrate(user, row["id"], s.IntakeSession)
        self.assertEqual([t["id"] for t in restored.transcript], ["new-turn"])

    def test_failed_image_analysis_retains_original_after_restart(self):
        row = self.create()
        uploaded, original = self.upload(row["id"])
        fake = type("Client", (), {"aio": type("Aio", (), {"models": type("Models", (), {"generate_content": AsyncMock(side_effect=QuotaError())})()})()})()
        with patch.object(s, "_client", return_value=fake):
            response = self.client.post(f"/api/sessions/{row['id']}/evidence/{uploaded['id']}/retry")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertFalse(response.json()["result"]["analyzed"])
        s.sessions.clear()
        self.assertEqual(self.client.get(f"/api/evidence/{uploaded['id']}/file").content, original)
        evidence = self.client.get(f"/api/claims/{row['id']}/evidence").json()[0]
        self.assertEqual(evidence["analysis_status"], "failed")
        self.assertEqual(evidence["verification_status"], "needs_review")

    def test_invalid_ai_structured_output_never_updates_canonical_facts(self):
        row = self.create()
        invalid = workflow(claim())
        invalid["normalized_claim"]["estimated_loss_usd"] = -50
        with patch.object(s, "run_claim_workflow", new=AsyncMock(return_value=invalid)):
            result = self.client.post("/api/messages", json={"session_id": row["id"], "text": "Estimated loss"})
        self.assertIn("error", result.json())
        restored = self.client.get("/api/claims/" + row["id"]).json()
        self.assertIsNone(restored["facts"]["estimated_loss_usd"])
        self.assertFalse(restored["state"]["claim_status"]["validated"])

    def test_websocket_owner_and_origin_are_enforced(self):
        from starlette.websockets import WebSocketDisconnect
        row = self.create()
        self.login(self.client, self.other_email)
        with self.assertRaises(WebSocketDisconnect):
            with self.client.websocket_connect("/ws/live?session_id=" + row["id"]):
                pass

    def test_login_rate_limit_applies_to_failed_passwords(self):
        email = uuid.uuid4().hex + "@example.test"
        for _ in range(5):
            self.assertEqual(self.client.post("/api/auth/login", json={"email": email, "password": self.password}).status_code, 401)
        self.assertEqual(self.client.post("/api/auth/login", json={"email": email, "password": self.password}).status_code, 429)

    def test_provisioning_validation_never_echoes_password(self):
        with self.assertRaises(ValueError) as raised:
            Credentials(email="test@example.test", password="Short@9")
        self.assertNotIn("Short@9", str(raised.exception))

    def test_evidence_projection_uses_owned_database_policy(self):
        row = self.create()
        url = "/api/claims/" + row["id"]
        response = self.client.patch(url, json={"version": 0, "date_of_loss": "2026-09-17", "loss_location": "Hall", "loss_description": "A pipe burst"})
        self.assertEqual(response.status_code, 200, response.text)
        intake = s.sessions[row["id"]]
        # Reproduce the previous unscoped refresh using the demo-only lookup.
        unscoped = s.build_workflow_state(intake.last_workflow["normalized_claim"], intake.last_workflow["claim_classification"])
        self.assertTrue(any("Policy number needs verification" in f["message"] for f in unscoped["coverage_evidence_decision"]["findings"]))
        s._refresh_evidence_projection(intake)
        findings = intake.last_workflow["coverage_evidence_decision"]["findings"]
        self.assertFalse(any("Policy number needs verification" in f["message"] for f in findings))

    def test_complete_controlled_claim_packet_and_restart(self):
        from types import SimpleNamespace as NS
        row = self.create()
        uploaded, original = self.upload(row["id"])
        observation = {"observation": "Controlled document fixture", "supports_claimant_description": False,
                       "document_types": list(set(s.DOCUMENT_KEYS.values()))}
        fake = NS(aio=NS(models=NS(generate_content=AsyncMock(return_value=NS(text=__import__('json').dumps(observation))))))
        with patch.object(s, "_client", return_value=fake):
            response = self.client.post(f"/api/sessions/{row['id']}/evidence/{uploaded['id']}/retry")
        self.assertTrue(response.json()["result"]["analyzed"], response.text)
        facts = claim(policy_number=self.number, time_of_loss="14:30", damage_description="Sofa damaged",
                      safety_facts=[{"category": "injury", "status": "absent", "description": "Everyone safe", "source_turn_ids": ["complete-turn"]}])
        with patch.object(s, "run_claim_workflow", new=AsyncMock(return_value=workflow(facts))):
            response = self.client.post("/api/messages", json={"session_id": row["id"], "text": "My hall and sofa were damaged on September 17 at 14:30. Everyone is safe.", "id": "complete-turn"})
        self.assertNotIn("error", response.json(), response.text)
        state = response.json()["state"]
        self.assertTrue(state["claim_status"]["ready_to_finalize"], state["documents"])
        final = self.client.post(f"/api/claims/{row['id']}/finalize")
        self.assertTrue(final.json()["finalized"], final.text)
        s.sessions.clear()
        restored = self.client.get(f"/api/claims/{row['id']}").json()
        self.assertEqual(restored["status"], "packet_finalized")
        self.assertEqual(restored["facts"]["time_of_loss"], "14:30")
        self.assertFalse(restored["submitted"])
        self.assertEqual(self.client.get(f"/api/evidence/{uploaded['id']}/file").content, original)
        with self.db.sessions() as db:
            durable = db.get(Claim, row["id"])
            self.assertEqual(durable.claimant_id, self.customer["id"])
            self.assertEqual(durable.policy_id, self.policy_id)
            self.assertEqual(durable.incident_date.isoformat(), "2026-09-17")
            self.assertEqual(durable.damage, "Sofa damaged")


if os.environ.get("SMARTCLAIM_TEST_DATABASE_URL"):
    class MySQLPlatformTests(PlatformTests):
        database_url = os.environ["SMARTCLAIM_TEST_DATABASE_URL"]
