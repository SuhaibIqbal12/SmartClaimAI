"""Current-worktree audit regressions; fictional fixtures, no provider calls."""
import asyncio
import json
import time
import unittest
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, patch

from live_demo import server as s
from test_regressions import claim, workflow


class AuditStateTests(unittest.TestCase):
    def test_packet_preserves_all_supplied_structured_facts(self):
        c = claim(time_of_loss="10:40 AM", damage_description="Sofa soaked by two feet of water",
                  safety_facts=[dict(category="injury", status="absent", description="Nobody hurt")])
        packet = workflow(c)["claim_intake_packet"]["markdown"]
        for value in [c["policyholder_name"], c["policy_number"], c["contact_method"],
                      c["date_of_loss"], c["reported_date"], c["time_of_loss"], c["loss_location"],
                      c["loss_description"], c["damage_description"], "Nobody hurt"]:
            with self.subTest(value=value):
                self.assertIn(value, packet)

    def test_reporting_date_error_does_not_clear_valid_incident_date(self):
        state = s._current_ui_state(s.IntakeSession("date", last_workflow=workflow(claim(reported_date="banana"))))
        self.assertTrue(state["completion"]["date_of_loss"]["complete"])
        self.assertEqual(state["progress"], 60)
        self.assertTrue(state["missing_blockers"])

    def test_empty_intake_does_not_claim_gemini_extraction(self):
        state = s._current_ui_state(s.IntakeSession("empty", last_workflow=s.build_initial_workflow_state()))
        self.assertFalse(any(e["title"] == "Gemini extraction complete" for e in state["events"]))

    def test_incident_description_is_not_a_police_report(self):
        state = s._current_ui_state(s.IntakeSession("report", last_workflow=workflow(claim(loss_description="The incident was a pipe bursting."))))
        self.assertEqual(state["fields"]["police"]["status"], "missing")

    def test_incident_time_and_damage_reach_notebook_fields(self):
        c = claim(time_of_loss="10:40 AM", damage_description="Sofa soaked")
        state = s._current_ui_state(s.IntakeSession("facts", last_workflow=workflow(c)))
        self.assertEqual(state["fields"]["incidentTime"]["value"], "10:40 AM")
        self.assertEqual(state["fields"]["damage"]["value"], "Sofa soaked")


class AuditAsyncTests(unittest.IsolatedAsyncioTestCase):
    async def test_concurrent_photo_retries_only_analyze_once(self):
        photo = dict(id="photo", data_url=s._data_url(b"ORIGINAL", "image/jpeg"),
                     claimant_description="", analysis_status="failed", retry_at=0)
        session = s.IntakeSession("retry-race", owner="owner", evidence_photos=[photo])
        s.sessions[session.session_id] = session
        self.addCleanup(s.sessions.pop, session.session_id, None)
        request = NS(cookies={"intake_owner": "owner"})
        await session.workflow_lock.acquire()
        model = AsyncMock(return_value=NS(text=json.dumps(dict(observation="Water", supports_claimant_description=False, document_types=[]))))
        with patch.object(s, "_client", return_value=NS(aio=NS(models=NS(generate_content=model)))), patch.object(s, "_current_ui_state", return_value={}):
            tasks = [asyncio.create_task(s.retry_evidence(session.session_id, photo["id"], request)) for _ in range(2)]
            await asyncio.sleep(0)
            session.workflow_lock.release()
            await asyncio.gather(*tasks)
        self.assertEqual(model.await_count, 1)
        self.assertEqual(len(session.camera_notes), 1)

    async def test_reset_cancels_http_photo_analysis(self):
        photo = dict(id="photo", data_url=s._data_url(b"ORIGINAL", "image/jpeg"), claimant_description="", analysis_status="pending")
        session = s.IntakeSession("photo-reset", evidence_photos=[photo])
        started = asyncio.Event()
        async def model(**kwargs):
            started.set()
            await asyncio.Event().wait()
        with patch.object(s, "_client", return_value=NS(aio=NS(models=NS(generate_content=model)))):
            task = asyncio.create_task(s._analyze_photo(session, photo))
            try:
                await started.wait()
                await s.discard_session(session)
                await asyncio.sleep(0)
                self.assertTrue(task.done(), "reset left a provider request running")
                self.assertTrue(task.cancelled())
            finally:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

    async def test_failed_capture_publication_leaves_original_retryable(self):
        session = s.IntakeSession("publication", last_frame=b"ORIGINAL", last_frame_id="frame", last_frame_at=time.monotonic())
        with self.assertRaises(RuntimeError):
            await s._pin_evidence_photo(session, {}, on_capture=AsyncMock(side_effect=RuntimeError("socket closed")))
        self.assertEqual(session.evidence_photos[0]["analysis_status"], "pending")
        self.assertIn("T1JJR0lOQUw=", session.evidence_photos[0]["data_url"])

    async def test_duplicate_http_turn_still_reports_failed_update(self):
        session = s.IntakeSession("failed-replay", owner="owner", workflow_error={"code": "provider_quota", "message": "Usage limit reached"})
        s.append_turn(session, "Claimant", "Maya", "same-id")
        s.sessions[session.session_id] = session
        self.addCleanup(s.sessions.pop, session.session_id, None)
        result = await s.typed_message(s.MessageRequest(session_id=session.session_id, text="Maya", id="same-id"), NS(cookies={"intake_owner": "owner"}))
        self.assertEqual(result.get("error"), "Usage limit reached")
        self.assertEqual(len(session.transcript), 1)


class AuditSecurityTests(unittest.TestCase):
    def test_chunked_api_body_cannot_bypass_size_limit(self):
        from fastapi.testclient import TestClient
        with TestClient(s.app, base_url="http://127.0.0.1:4177") as client:
            body = b" " * 20000 + b"{}"
            response = client.post("/api/sessions", headers={"Origin":"http://127.0.0.1:4177", "Content-Type":"application/json"}, content=iter([body[:10000], body[10000:]]))
            self.assertEqual(response.status_code, 413)

    def test_small_streamed_message_body_still_parses(self):
        from fastapi.testclient import TestClient
        with TestClient(s.app, base_url="http://127.0.0.1:4177") as client:
            headers={"Origin":"http://127.0.0.1:4177", "Content-Type":"application/json"}
            sid=client.post("/api/sessions", headers=headers).json()["session_id"]
            body=json.dumps(dict(session_id=sid,text="Maya",id="streamed")).encode()
            with patch.object(s,"run_claim_workflow",new=AsyncMock(return_value=workflow(claim()))):
                response=client.post("/api/messages",headers=headers,content=iter([body[:20],body[20:]]))
            self.assertEqual(response.status_code,200)
            self.assertTrue(response.json()["state"]["claim_status"]["updated_in_session"])


class AuditGraphTests(unittest.IsolatedAsyncioTestCase):
    async def test_actual_adk_runner_projects_all_facts_and_registered_evidence(self):
        import agent
        from google.adk.agents import LlmAgent
        c = claim(time_of_loss="10:40 AM", damage_description="Sofa soaked", safety_facts=[dict(category="injury", status="absent", description="Nobody hurt")])
        c = s.ClaimNarrative.model_validate(c).model_dump()
        classification = workflow(c)["claim_classification"]
        async def model_output(node, ctx):
            value = c if node.output_key == "normalized_claim" else classification
            yield agent._state_event(node.name, "Controlled model output", {node.output_key: value})
        captured = []
        evidence = [dict(id="camera-1", document_types=["damage_photo"])]
        with patch.object(LlmAgent, "_run_async_impl", model_output), patch.dict(agent.os.environ, {"GOOGLE_API_KEY": "controlled-test-key"}):
            result = await agent.run_claim_workflow("[u1] Claimant: Fictional flood claim", received_evidence=evidence, on_extracted=captured.append)
        self.assertEqual(len(captured), 1)
        for key in ["policyholder_name", "policy_number", "contact_method", "date_of_loss", "reported_date", "time_of_loss", "loss_location", "loss_description", "damage_description", "safety_facts"]:
            self.assertEqual(result["normalized_claim"][key], c[key])
        self.assertEqual(result["document_checklist"]["items"][0]["evidence_ids"], ["camera-1"])
        self.assertEqual(result["field_validation"]["intake_status"], "valid")
        self.assertEqual(result["fraud_safety_gate"]["final_routing_decision"], "needs_docs")
        self.assertIn("10:40 AM", result["claim_intake_packet"]["markdown"])

    async def test_actual_adk_classifier_failure_preserves_validated_extraction(self):
        import agent
        from google.adk.agents import LlmAgent
        from test_reliability import QuotaError
        async def model_output(node, ctx):
            if node.output_key == "claim_classification":
                raise QuotaError("controlled provider failure")
            yield agent._state_event(node.name, "Controlled model output", {node.output_key: claim()})
        captured = []
        with patch.object(LlmAgent, "_run_async_impl", model_output), patch.dict(agent.os.environ, {"GOOGLE_API_KEY": "controlled-test-key"}):
            with self.assertRaises(QuotaError):
                await agent.run_claim_workflow("[u1] Claimant: Fictional flood claim", on_extracted=captured.append)
        self.assertEqual(captured[0]["normalized_claim"]["contact_method"], "maya@example.com")
        self.assertEqual(captured[0]["field_validation"]["intake_status"], "valid")

    async def test_missing_credentials_fails_before_sdk_or_runner_construction(self):
        import agent
        with patch.dict(agent.os.environ, {"GOOGLE_API_KEY": "", "GEMINI_API_KEY": "", "GOOGLE_GENAI_USE_VERTEXAI": "False"}), patch.object(agent, "Runner") as runner:
            with self.assertRaises(agent.MissingClaimCredentials) as caught:
                await agent.run_claim_workflow("Claimant: Fictional claim")
        runner.assert_not_called()
        self.assertEqual(s.classify_failure(caught.exception).code, "provider_access")


if __name__ == "__main__":
    unittest.main()
