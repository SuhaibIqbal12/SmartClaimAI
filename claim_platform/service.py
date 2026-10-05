"""Only this service writes product data. The model never gets a DB connection."""
import base64
import hashlib
import io
import json
import os
import secrets
import time
from datetime import date, timedelta
from pathlib import Path

from fastapi import HTTPException
from PIL import Image, UnidentifiedImageError
from sqlalchemy import select, update, delete
from sqlalchemy.exc import IntegrityError

from agent import blank_claim, build_workflow_state
from schemas import ClaimNarrative
from policy_directory import normalize_policy_number, policy_provider
from live_demo.failures import Failure
from .models import Account, AuthLimit, SecurityEvent, Claimant, Claim, Evidence, Login, Policy, Turn, now, uid

SNAPSHOT_FIELDS = ("normalized_claim", "classification", "route", "last_workflow", "last_workflow_key",
                   "extracted_revision", "finalized_revision", "workflow_error", "updates_paused",
                   "camera_notes", "sketch", "revision", "sketch_revision")


def password_hash(password, salt=None):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 600_000).hex()
    return f"pbkdf2_sha256$600000${salt}${digest}"


def password_matches(password, stored):
    try:
        _, _, salt, _ = stored.split("$")
        return secrets.compare_digest(password_hash(password, salt), stored)
    except (ValueError, TypeError):
        return False


class ClaimService:
    def __init__(self, database, storage):
        self.db = database
        self.storage = Path(storage).resolve()
        self.storage.mkdir(parents=True, exist_ok=True, mode=0o700)
        self._dummy_hash = password_hash(secrets.token_urlsafe(32))

    def authenticate(self, token):
        if not token:
            raise HTTPException(401, "Please sign in")
        with self.db.sessions() as db:
            login = db.get(Login, hashlib.sha256(token.encode()).hexdigest())
            if not login or login.expires_at <= now():
                raise HTTPException(401, "Your sign-in expired. Please sign in again")
            account = db.get(Account, login.account_id)
            return {"id": account.id, "role": account.role, "claimant_id": account.claimant_id, "email": account.email}

    def login(self, credentials):
        with self.db.sessions.begin() as db:
            account = db.scalar(select(Account).where(Account.email == credentials.email).with_for_update())
            valid = password_matches(credentials.password, account.password_hash if account else self._dummy_hash)
            db.add(SecurityEvent(account_id=account.id if account else None, action="login", outcome="success" if valid else "denied"))
            # Bounded active tokens per account, all old tokens revoked at sign-in.
            if valid and account:
                db.execute(delete(Login).where(Login.account_id == account.id))
                token = secrets.token_urlsafe(32)
                db.add(Login(token_hash=hashlib.sha256(token.encode()).hexdigest(), account_id=account.id,
                             expires_at=now() + timedelta(hours=8)))
        if not valid or not account:
            raise HTTPException(401, "Email or password is incorrect")
        return token

    def reserve_auth_attempt(self, host, identity, operation="login"):
        """Atomic, shared fixed windows. Failed attempts survive process restarts."""
        limits = {hashlib.sha256(f"{operation}:ip:{host}".encode()).hexdigest(): 30,
                  hashlib.sha256(f"{operation}:account:{identity}".encode()).hexdigest(): 5}
        stamp = now()
        allowed = True
        reservations = []
        with self.db.sessions.begin() as db:
            for key, limit in sorted(limits.items()):
                values = dict(key=key, attempts=0, expires_at=stamp + timedelta(minutes=1))
                if self.db.engine.dialect.name == "mysql":
                    from sqlalchemy.dialects.mysql import insert
                    statement = insert(AuthLimit).values(**values)
                    statement = statement.on_duplicate_key_update(key=statement.inserted.key)
                else:
                    from sqlalchemy.dialects.sqlite import insert
                    statement = insert(AuthLimit).values(**values).on_conflict_do_nothing(index_elements=["key"])
                db.execute(statement)
                db.execute(update(AuthLimit).where(AuthLimit.key == key, AuthLimit.expires_at <= stamp)
                           .values(attempts=0, expires_at=stamp + timedelta(minutes=1)))
                result = db.execute(update(AuthLimit).where(AuthLimit.key == key, AuthLimit.attempts < limit)
                                    .values(attempts=AuthLimit.attempts + 1))
                allowed = bool(result.rowcount) and allowed
                expires = db.scalar(select(AuthLimit.expires_at).where(AuthLimit.key == key))
                reservations.append((key, expires))
            if not allowed:
                db.add(SecurityEvent(action=operation, outcome="rate_limited"))
        if not allowed:
            raise HTTPException(429, "Too many attempts. Wait one minute")
        return tuple(reservations)

    def release_auth_attempt(self, keys):
        # Release this successful attempt only; keep other outstanding failures.
        with self.db.sessions.begin() as db:
            for key, expires in sorted(keys):
                db.execute(update(AuthLimit).where(AuthLimit.key == key, AuthLimit.expires_at == expires, AuthLimit.attempts > 0)
                           .values(attempts=AuthLimit.attempts - 1))

    def audit(self, account_id, action, resource_id=None):
        with self.db.sessions.begin() as db:
            db.add(SecurityEvent(account_id=account_id, action=action, outcome="success", resource_id=resource_id))

    def security_events(self, user):
        self.admin(user)
        with self.db.sessions() as db:
            rows = db.scalars(select(SecurityEvent).order_by(SecurityEvent.created_at.desc(), SecurityEvent.id.desc()).limit(200))
            return [{"id": r.id, "account_id": r.account_id, "action": r.action,
                     "outcome": r.outcome, "resource_id": r.resource_id, "created_at": r.created_at} for r in rows]

    def change_password(self, user, data):
        valid = False
        with self.db.sessions.begin() as db:
            account = db.scalar(select(Account).where(Account.id == user["id"]).with_for_update())
            valid = account is not None and password_matches(data.current_password, account.password_hash)
            db.add(SecurityEvent(account_id=user["id"], action="password_change", outcome="success" if valid else "denied"))
            if valid:
                account.password_hash = password_hash(data.new_password)
                account.reset_hash = account.reset_expires_at = None
                db.execute(delete(Login).where(Login.account_id == account.id))
        if not valid:
            raise HTTPException(403, "Current password is incorrect")

    def issue_password_reset(self, email):
        """Operator-only CLI, after independent identity verification. Never HTTP."""
        with self.db.sessions.begin() as db:
            account = db.scalar(select(Account).where(Account.email == email).with_for_update())
            if account is None:
                raise ValueError("Account not found")
            token = secrets.token_urlsafe(32)
            account.reset_hash = hashlib.sha256(token.encode()).hexdigest()
            account.reset_expires_at = now() + timedelta(minutes=15)
            db.add(SecurityEvent(account_id=account.id, action="reset_issued", outcome="success"))
        return token

    def reset_password(self, data):
        account_id = None
        with self.db.sessions.begin() as db:
            account = db.scalar(select(Account).where(Account.reset_hash == hashlib.sha256(data.token.encode()).hexdigest()).with_for_update())
            if account and account.reset_expires_at and account.reset_expires_at > now():
                account_id = account.id
                account.password_hash = password_hash(data.new_password)
                account.reset_hash = account.reset_expires_at = None
                db.execute(delete(Login).where(Login.account_id == account.id))
            db.add(SecurityEvent(account_id=account_id, action="password_reset", outcome="success" if account_id else "denied"))
        if not account_id:
            raise HTTPException(400, "Recovery code is invalid or expired")
        return account_id

    def logout(self, token):
        with self.db.sessions.begin() as db:
            hashed = hashlib.sha256((token or "").encode()).hexdigest()
            login = db.get(Login, hashed)
            if login:
                db.add(SecurityEvent(account_id=login.account_id, action="logout", outcome="success"))
                db.delete(login)

    @staticmethod
    def admin(user):
        if user["role"] != "admin":
            raise HTTPException(403, "Administrator access is required")

    def add_customer(self, data):
        try:
            with self.db.sessions.begin() as db:
                customer = Claimant(id=uid(), name=data.name, email=data.email, phone=data.phone)
                db.add(customer)
                db.flush()
                db.add(Account(email=data.email, password_hash=password_hash(data.password), claimant_id=customer.id))
                return self.customer_dict(customer)
        except IntegrityError:
            raise HTTPException(409, "A customer with this email already exists") from None

    def add_admin(self, credentials):
        with self.db.sessions.begin() as db:
            if db.scalar(select(Account.id).where(Account.role == "admin")):
                raise ValueError("An administrator already exists; use an existing administrator")
            db.add(Account(email=credentials.email, password_hash=password_hash(credentials.password), role="admin"))

    @staticmethod
    def customer_dict(row):
        return {"id": row.id, "name": row.name, "email": row.email, "phone": row.phone}

    def customers(self, user):
        with self.db.sessions() as db:
            query = select(Claimant).order_by(Claimant.created_at.desc()).limit(200)
            if user["role"] != "admin":
                query = query.where(Claimant.id == user["claimant_id"])
            return [self.customer_dict(r) for r in db.scalars(query)]

    def add_policy(self, data):
        try:
            with self.db.sessions.begin() as db:
                if not db.get(Claimant, data.claimant_id):
                    raise HTTPException(404, "Customer not found")
                policy = Policy(id=uid(), **data.model_dump(exclude={"coverages", "deductibles"}),
                                normalized_number=normalize_policy_number(data.policy_number),
                                terms={"coverages": data.coverages, "deductibles": data.deductibles})
                db.add(policy)
                return policy.id
        except IntegrityError:
            raise HTTPException(409, "Policy number already exists") from None

    @staticmethod
    def policy_dict(row, customer):
        return {"id": row.id, "found": True, "claimant_id": row.claimant_id, "policy_number": row.policy_number,
                "policyholder_name": customer.name, "policy_line": row.policy_type, "status": row.status,
                "effective_start": row.effective_start.isoformat(), "effective_end": row.effective_end.isoformat(),
                "effective_period": f"{row.effective_start} to {row.effective_end}", **row.terms}

    def policies(self, user):
        with self.db.sessions() as db:
            query = select(Policy, Claimant).join(Claimant).order_by(Policy.created_at.desc()).limit(200)
            if user["role"] != "admin":
                query = query.where(Policy.claimant_id == user["claimant_id"])
            return [self.policy_dict(p, c) for p, c in db.execute(query)]

    def policy_lookup(self, user, number):
        with self.db.sessions() as db:
            query = select(Policy, Claimant).join(Claimant).where(Policy.normalized_number == normalize_policy_number(number))
            if user["role"] != "admin":
                query = query.where(Policy.claimant_id == user["claimant_id"])
            result = db.execute(query).first()
            return self.policy_dict(*result) if result else {"found": False, "policy_number": number, "message": "No policy matched your account. Check the number or contact support."}

    def scoped_lookup(self, claimant_id, number):
        return self.policy_lookup({"role": "claimant", "claimant_id": claimant_id}, number)

    def create_claim(self, user, data):
        if user["role"] != "claimant" or not user["claimant_id"]:
            raise HTTPException(403, "Sign in as a claimant to start a claim")
        policy = self.policy_lookup(user, data.policy_number)
        if not policy["found"]:
            raise HTTPException(404, policy["message"])
        def existing(db):
            return db.scalar(select(Claim).where(Claim.claimant_id == user["claimant_id"], Claim.idempotency_key == data.idempotency_key))
        try:
            with self.db.sessions.begin() as db:
                row = existing(db)
                if row:
                    if row.policy_id != policy["id"]:
                        raise HTTPException(409, "This request key already belongs to another policy")
                    return row.id
                customer = db.get(Claimant, user["claimant_id"])
                facts = blank_claim()
                facts.update(policyholder_name=customer.name, policy_number=policy["policy_number"], contact_method=customer.phone or customer.email)
                with policy_provider(lambda n: self.scoped_lookup(customer.id, n)):
                    workflow = build_workflow_state(facts)
                snapshot = dict(normalized_claim=workflow["normalized_claim"], classification=workflow["claim_classification"],
                                last_workflow=workflow, last_workflow_key="0", revision=0, extracted_revision=0,
                                finalized_revision=-1, route=workflow["fraud_safety_gate"]["final_routing_decision"],
                                camera_notes=[], workflow_error=None, updates_paused=False, sketch=None, sketch_revision=0)
                row = Claim(id=uid(), claimant_id=customer.id, policy_id=policy["id"], idempotency_key=data.idempotency_key,
                            workflow=snapshot, provenance={f: {"kind": "system_verified", "source": "policy_directory"} for f in ("policyholder_name", "policy_number", "contact_method")})
                db.add(row)
                return row.id
        except IntegrityError:
            with self.db.sessions() as db:
                row = existing(db)
                if row and row.policy_id == policy["id"]:
                    return row.id
            raise HTTPException(409, "Please retry this claim request") from None

    def authorized_claim(self, db, user, claim_id):
        row = db.get(Claim, claim_id)
        if not row or (user["role"] != "admin" and row.claimant_id != user["claimant_id"]):
            raise HTTPException(404, "Claim not found")
        return row

    @staticmethod
    def claim_dict(row):
        return {"id": row.id, "claimant_id": row.claimant_id, "policy_id": row.policy_id, "status": row.status,
                "version": row.version, "created_at": row.created_at.isoformat(), "updated_at": row.updated_at.isoformat(),
                "facts": row.workflow.get("normalized_claim"), "provenance": row.provenance,
                "workflow_current": row.workflow.get("last_workflow_key") == str(row.workflow.get("revision", 0)),
                "workflow_error": row.workflow.get("workflow_error"), "submitted": False}

    def claims(self, user):
        with self.db.sessions() as db:
            query = select(Claim).order_by(Claim.updated_at.desc()).limit(200)
            if user["role"] != "admin":
                query = query.where(Claim.claimant_id == user["claimant_id"])
            return [self.claim_dict(r) for r in db.scalars(query)]

    def claim(self, user, claim_id):
        with self.db.sessions() as db:
            return self.claim_dict(self.authorized_claim(db, user, claim_id))

    def hydrate(self, user, claim_id, session_type):
        with self.db.sessions() as db:
            row = self.authorized_claim(db, user, claim_id)
            session = session_type(session_id=row.id, owner=user["id"])
            for key in SNAPSHOT_FIELDS:
                if key in row.workflow:
                    setattr(session, key, row.workflow[key])
            session.transcript = [{"id": t.turn_id, "speaker": t.speaker, "text": t.text} for t in db.scalars(select(Turn).where(Turn.claim_id == row.id).order_by(Turn.position))]
            for photo in db.scalars(select(Evidence).where(Evidence.claim_id == row.id).order_by(Evidence.created_at)):
                details = dict(photo.details)
                if details.get("analysis_status") == "processing":
                    details["analysis_status"] = "pending"
                details["data_url"] = f"data:{photo.mime_type};base64," + base64.b64encode(self.read_file(photo)).decode()
                session.evidence_photos.append(details)
            session.durable_version = row.version
            session.durable_claimant_id = row.claimant_id
            session.durable_corrections = row.corrections
            session.durable_provenance = row.provenance
            error = session.workflow_error or next((p.get("error") for p in session.evidence_photos if p.get("error")), None)
            if session.updates_paused and error:
                seconds = min(60, max(0, error.get("retry_after", 30)))
                session.retry_failure = Failure(error["code"], error["message"], seconds)
                session.retry_at = time.monotonic() + seconds
            session.durable_hash = self.snapshot_hash(session)
            return session

    @staticmethod
    def snapshot(session):
        return {key: getattr(session, key) for key in SNAPSHOT_FIELDS}

    def snapshot_hash(self, session):
        # Provider cooldown timestamps are process-local and not persisted.
        photos = [{k: v for k, v in p.items() if k != "retry_at"} for p in session.evidence_photos]
        return hashlib.sha256(json.dumps([self.snapshot(session), session.transcript, photos], sort_keys=True).encode()).hexdigest()

    def checkpoint(self, session):
        if not hasattr(session, "durable_version"):
            return
        digest = self.snapshot_hash(session)
        if digest == getattr(session, "durable_hash", None):
            return
        snapshot = self.snapshot(session)
        facts = ClaimNarrative.model_validate(snapshot["normalized_claim"]).model_dump()
        snapshot["normalized_claim"] = facts
        provenance = dict(session.durable_provenance)
        with self.db.sessions() as db:
            customer = db.get(Claimant, session.durable_claimant_id)
            verified_contact = customer.phone or customer.email
        if facts["contact_method"] != verified_contact and "contact_method" not in session.durable_corrections:
            provenance["contact_method"] = {"kind": "unconfirmed"}
        known_turns = {t["id"] for t in session.transcript if t["speaker"] == "Claimant"}
        for source in facts.get("fact_sources", []):
            field = source["field"]
            ids = source["source_turn_ids"]
            if field not in session.durable_corrections and provenance.get(field, {}).get("kind") != "system_verified":
                # Source IDs alone are not proof the model interpreted a turn correctly.
                provenance[field] = {"kind": "unconfirmed", "source_turn_ids": [i for i in ids if i in known_turns]}
        for field, value in facts.items():
            if field not in provenance and value not in (None, [], "not specified", "unknown", ""):
                provenance[field] = {"kind": "ai_inference" if facts.get("assumptions") else "unconfirmed"}
        new_files = []
        try:
            with self.db.sessions.begin() as db:
                status = "draft"
                if snapshot["last_workflow_key"] == str(session.revision):
                    status = "ready_for_review" if session.route == "ready_for_adjuster" else session.route
                if session.finalized_revision == session.revision and session.route == "ready_for_adjuster":
                    status = "packet_finalized"
                try:
                    incident_date = date.fromisoformat(facts["date_of_loss"])
                except ValueError:
                    incident_date = None
                result = db.execute(update(Claim).where(Claim.id == session.session_id, Claim.version == session.durable_version).values(
                    workflow=snapshot, version=session.durable_version + 1, status=status, provenance=provenance,
                    corrections=session.durable_corrections, incident_date=incident_date, incident_time=facts["time_of_loss"],
                    location=facts["loss_location"], description=facts["loss_description"], damage=facts["damage_description"]))
                if result.rowcount != 1:
                    raise HTTPException(409, "This claim changed in another session. Reload it before continuing")
                existing = {t.turn_id for t in db.scalars(select(Turn).where(Turn.claim_id == session.session_id))}
                for position, turn in enumerate(session.transcript):
                    if turn["id"] not in existing:
                        db.add(Turn(claim_id=session.session_id, turn_id=turn["id"], position=position, speaker=turn["speaker"], text=turn["text"]))
                for photo in session.evidence_photos:
                    record = db.get(Evidence, photo["id"])
                    if not record:
                        data = base64.b64decode(photo["data_url"].split(",", 1)[1], validate=True)
                        mime = self.validate_image(data)
                        key = uid() + (".jpg" if mime == "image/jpeg" else ".png")
                        path = self.storage / key
                        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                        new_files.append(path)
                        with os.fdopen(fd, "wb") as file:
                            file.write(data)
                            file.flush()
                            os.fsync(file.fileno())
                        record = Evidence(id=photo["id"], claim_id=session.session_id, request_key=photo.get("frame_id") or photo["id"],
                                          storage_key=key, file_name=key, mime_type=mime, byte_count=len(data), sha256=hashlib.sha256(data).hexdigest())
                        db.add(record)
                    record.details = {k: v for k, v in photo.items() if k not in {"data_url", "retry_at"}}
                    record.analysis_status = photo["analysis_status"]
                    # Neither a model nor a claimant can certify authenticity.
                    record.verification_status = "needs_review"
            session.durable_version += 1
            session.durable_provenance = provenance
            session.durable_hash = digest
        except BaseException:
            for path in new_files:
                path.unlink(missing_ok=True)
            raise

    @staticmethod
    def validate_image(data):
        if not 0 < len(data) <= 5 * 1024 * 1024:
            raise HTTPException(422, "Evidence must be an image no larger than 5 MB")
        try:
            with Image.open(io.BytesIO(data)) as image:
                if image.format not in {"JPEG", "PNG"} or image.width * image.height > 20_000_000:
                    raise ValueError()
                mime = "image/jpeg" if image.format == "JPEG" else "image/png"
                image.verify()
            return mime
        except (ValueError, OSError, UnidentifiedImageError, Image.DecompressionBombError):
            raise HTTPException(422, "Use a valid JPEG or PNG image under 20 megapixels") from None

    def read_file(self, record):
        path = (self.storage / record.storage_key).resolve()
        if path.parent != self.storage or path.is_symlink():
            raise HTTPException(404, "Evidence file unavailable")
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != record.sha256:
            raise HTTPException(503, "Evidence integrity check failed; contact support")
        return data

    def evidence(self, user, claim_id):
        with self.db.sessions() as db:
            self.authorized_claim(db, user, claim_id)
            return [{"id": r.id, "claim_id": r.claim_id, "mime_type": r.mime_type, "bytes": r.byte_count,
                     "sha256": r.sha256, "analysis_status": r.analysis_status, "verification_status": r.verification_status,
                     "analysis": r.details, "created_at": r.created_at.isoformat()} for r in db.scalars(select(Evidence).where(Evidence.claim_id == claim_id))]

    def evidence_file(self, user, evidence_id):
        with self.db.sessions() as db:
            row = db.get(Evidence, evidence_id)
            if not row:
                raise HTTPException(404, "Evidence not found")
            self.authorized_claim(db, user, row.claim_id)
            return self.read_file(row), row.mime_type

    def apply_corrections(self, session, patch):
        if patch.version != session.durable_version:
            raise HTTPException(409, "This claim changed. Reload before saving")
        values = patch.model_dump(mode="json", exclude_none=True, exclude={"version"})
        safety = values.pop("safety_status", None)
        if safety:
            values["safety_facts"] = [{"category": "injury", "status": "absent" if safety == "safe" else "present" if safety == "unsafe" else "uncertain", "description": {"safe": "Everyone is safe; no injuries reported", "unsafe": "Claimant reports an immediate safety concern", "unknown": "Safety not confirmed"}[safety], "source_turn_ids": []}]
            values["injuries_or_safety_concerns"] = [] if safety != "unsafe" else ["Immediate safety concern reported"]
        session.durable_corrections = {**session.durable_corrections, **values}
        session.durable_provenance = {**session.durable_provenance, **{k: {"kind": "claimant_provided", "source": "review_form"} for k in values}}
        session.revision += 1
        facts = {**session.normalized_claim, **values}
        with policy_provider(lambda n: self.scoped_lookup(session.durable_claimant_id, n)):
            workflow = build_workflow_state(ClaimNarrative.model_validate(facts).model_dump(), session.classification,
                                            [{"id": p["id"], "document_types": p.get("document_types", [])} for p in session.evidence_photos])
        session.last_workflow = workflow
        session.normalized_claim = workflow["normalized_claim"]
        session.route = workflow["fraud_safety_gate"]["final_routing_decision"]
        session.last_workflow_key = str(session.revision)
        session.extracted_revision = session.revision
        session.workflow_error = None
        self.checkpoint(session)
