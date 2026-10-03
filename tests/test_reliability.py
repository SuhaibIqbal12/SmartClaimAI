"""Failure boundaries exercised with controlled provider responses; no live calls."""
import asyncio
import base64
import io
import json
import logging
import time
import unittest
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, patch

import agent
from google.adk.events import Event, EventActions
from live_demo import server as s
from live_demo.failures import classify_failure, log_failure, RetryDeferred
from live_demo.live_tools import SYSTEM_INSTRUCTION, tool_declarations
from test_regressions import claim, workflow


class QuotaError(Exception):
    code = 429
    status = 'RESOURCE_EXHAUSTED'


class BoundaryTests(unittest.TestCase):
    def test_safe_provider_mapping_and_logging(self):
        secret = 'API_KEY=secret-name-and-private-claim'
        exc = QuotaError(secret)
        failure = classify_failure(exc)
        self.assertEqual(failure.code, 'provider_quota')
        self.assertGreater(failure.retry_after, 0)
        stream = io.StringIO()
        logger = logging.getLogger('safe-test')
        handler = logging.StreamHandler(stream)
        logger.addHandler(handler)
        try:
            incident = log_failure(logger, 'claim_workflow', exc, failure)
        finally:
            logger.removeHandler(handler)
        self.assertIn('QuotaError', stream.getvalue())
        self.assertIn('429', stream.getvalue())
        self.assertNotIn(secret, stream.getvalue())
        self.assertNotIn(secret, failure.message)
        self.assertEqual(len(incident), 12)

    def test_error_categories_are_distinct(self):
        for code, category in [(403, 'provider_access'), (404, 'provider_model'), (503, 'provider_unavailable')]:
            exc = Exception('do not echo')
            exc.code = code
            self.assertEqual(classify_failure(exc).code, category)
        self.assertEqual(classify_failure(TimeoutError()).code, 'provider_timeout')
        self.assertEqual(classify_failure(ValueError('private data')).code, 'application_error')

    def test_draft_cannot_be_finalized_by_natural_language(self):
        session = s.IntakeSession('draft', last_workflow=workflow(claim(contact_method='not specified')))
        session.last_workflow_key = '0'
        s.append_turn(session, 'Agent', 'Your claim is complete. Goodbye.')
        self.assertFalse(s.finalize_packet(session)['finalized'])
        self.assertFalse(s.claim_status(session)['durably_saved'])
        self.assertFalse(s.claim_status(session)['submitted'])

    def test_complete_packet_requires_current_revision_and_capture_registry(self):
        received = [{'id': t, 'document_types': [t]} for t in ['damage_photo','drying_invoice','repair_estimate','ownership_receipt']]
        w = agent.build_workflow_state(claim(), workflow(claim())['claim_classification'], received)
        session = s.IntakeSession('ready', last_workflow=w, last_workflow_key='0')
        self.assertTrue(s.finalize_packet(session)['finalized'])
        s.append_turn(session, 'Claimant', 'Actually, the date was October 1.')
        self.assertFalse(s.claim_status(session)['finalized'])
        self.assertFalse(s.finalize_packet(session)['finalized'])

    def test_completion_and_progress_come_from_backend(self):
        c = claim(damage_description='Sofa and furniture damaged by two feet of water', safety_facts=[dict(category='injury',status='absent',description='Safe now')])
        session = s.IntakeSession('progress')
        session.last_workflow = workflow(c)
        state = s._current_ui_state(session)
        for name in ['policyholder_name', 'policy_number', 'date_of_loss', 'damage', 'safety']:
            self.assertTrue(state['completion'][name]['complete'])
        self.assertEqual(state['progress'], 60)
        self.assertFalse(state['completion']['evidence']['complete'])

    def test_invalid_date_is_not_completed(self):
        session = s.IntakeSession('bad-date', last_workflow=workflow(claim(date_of_loss='2026-02-30')))
        self.assertFalse(s._current_ui_state(session)['completion']['date_of_loss']['complete'])

    def test_visual_support_never_means_authenticity(self):
        self.assertIn('image authenticity', SYSTEM_INSTRUCTION)
        names = [d.name for t in tool_declarations() for d in t.function_declarations]
        self.assertIn('finalize_claim_packet', names)
        self.assertIn('durable saving', SYSTEM_INSTRUCTION)

    def test_no_injuries_does_not_require_medical_documents_for_auto(self):
        c = claim(policy_number='AUTO-90210', policyholder_name='Jordan Lee', date_of_loss='2026-09-01', safety_facts=[dict(category='injury',status='absent',description='No injuries')])
        w = workflow(c, 'auto_collision')
        self.assertNotIn('Medical documentation for any injuries', [d['item'] for d in w['document_checklist']['items']])
        self.assertNotEqual(w['fraud_safety_gate']['final_routing_decision'], 'emergency_escalation')

    def test_sketch_export_extension_matches_actual_mime(self):
        session = s.IntakeSession('sketch', sketch={'data_url': 'data:image/jpeg;base64,AAAA'})
        self.assertEqual(s.sketch_filename(session), 'sketch.jpg')


class AsyncBoundaryTests(unittest.IsolatedAsyncioTestCase):
    async def test_adk_extraction_callback_precedes_later_provider_failure(self):
        extracted = agent.build_workflow_state(claim())
        class Runner:
            def __init__(self, **kwargs): pass
            async def run_async(self, **kwargs):
                yield Event(author='ValidateRequiredClaimFields', actions=EventActions(state_delta={
                    'normalized_claim': extracted['normalized_claim'],
                    'field_validation': extracted['field_validation']}))
                raise QuotaError('private provider payload')
        callback = AsyncMock()
        with patch.object(agent, 'Runner', Runner), patch.dict(agent.os.environ, {'GOOGLE_API_KEY': 'controlled-test-key'}):
            with self.assertRaises(QuotaError):
                await agent.run_claim_workflow('Claimant: My name is Maya Singh.', on_extracted=callback)
        callback.assert_awaited_once()
        self.assertEqual(callback.call_args.args[0]['normalized_claim']['policyholder_name'], 'Maya Singh')

    async def test_extraction_survives_classifier_quota_and_is_published(self):
        session = s.IntakeSession('partial')
        s.append_turn(session, 'Claimant', 'My name is Maya Singh. Policy H0-44721.')
        events = []
        async def run(text, **kwargs):
            await kwargs['on_extracted'](agent.build_workflow_state(claim()))
            raise QuotaError('private')
        async def publish(state): events.append(state)
        with patch.object(s, 'run_claim_workflow', side_effect=run):
            with self.assertRaises(QuotaError): await s._run_workflow_cached(session, publish)
        state = s._current_ui_state(session)
        self.assertEqual(state['fields']['claimant']['value'], 'Maya Singh')
        self.assertGreater(state['progress'], 0)
        self.assertEqual(events[0]['fields']['policy']['value'], 'H0-44721')
        self.assertFalse(state['claim_status']['updated_in_session'])
        self.assertFalse(state['claim_status']['ready_to_finalize'])
        self.assertEqual(state['workflow_error']['code'], 'provider_quota')

    async def test_retry_resumes_extraction_only_for_the_same_revision(self):
        session = s.IntakeSession('resume')
        s.append_turn(session, 'Claimant', 'My name is Maya Singh.')
        async def fail(*args, **kwargs):
            await kwargs['on_extracted'](agent.build_workflow_state(claim()))
            raise QuotaError()
        with patch.object(s, 'run_claim_workflow', side_effect=fail):
            with self.assertRaises(QuotaError): await s._run_workflow_cached(session)
        session.retry_at = 0
        with patch.object(s, 'run_claim_workflow', new=AsyncMock(return_value=workflow(claim()))) as run:
            await s._run_workflow_cached(session, manual_retry=True)
            self.assertEqual(run.call_args.kwargs['normalized_claim']['policyholder_name'], 'Maya Singh')
        s.append_turn(session, 'Claimant', 'Actually, the date was October 1.')
        with patch.object(s, 'run_claim_workflow', new=AsyncMock(return_value=workflow(claim()))) as run:
            await s._run_workflow_cached(session)
            self.assertIsNone(run.call_args.kwargs['normalized_claim'])

    async def test_quota_cooldown_prevents_duplicate_provider_calls(self):
        session = s.IntakeSession('quota')
        s.append_turn(session, 'Claimant', 'New claim')
        with patch.object(s, 'run_claim_workflow', new=AsyncMock(side_effect=QuotaError('private'))) as run:
            with self.assertRaises(QuotaError): await s._run_workflow_cached(session)
            with self.assertRaises(RetryDeferred): await s._run_workflow_cached(session)
            run.assert_awaited_once()

    async def test_concurrent_sync_requests_share_one_workflow(self):
        session = s.IntakeSession('concurrent')
        s.append_turn(session, 'Claimant', 'Claim details')
        async def run(*args, **kwargs):
            await asyncio.sleep(.01)
            return workflow(claim())
        with patch.object(s, 'run_claim_workflow', side_effect=run) as call:
            results = await asyncio.gather(s._run_workflow_cached(session), s._run_workflow_cached(session))
        self.assertEqual(call.await_count, 1)
        self.assertIs(results[0], results[1])

    async def test_stale_partial_and_full_results_cannot_overwrite_correction(self):
        session = s.IntakeSession('correction')
        s.append_turn(session, 'Claimant', 'September 30.', 'first')
        count = 0
        async def run(*args, **kwargs):
            nonlocal count
            count += 1
            if count == 1:
                s.append_turn(session, 'Claimant', 'Actually, October 1.', 'second')
                await kwargs['on_extracted'](agent.build_workflow_state(claim(date_of_loss='2026-09-30')))
                self.assertIsNone(session.last_workflow)
                return workflow(claim(date_of_loss='2026-09-30'))
            await kwargs['on_extracted'](agent.build_workflow_state(claim(date_of_loss='2026-10-01')))
            return workflow(claim(date_of_loss='2026-10-01'))
        with patch.object(s, 'run_claim_workflow', side_effect=run):
            await s._run_workflow_cached(session)
        self.assertEqual(s._current_ui_state(session)['fields']['date']['value'], '2026-10-01')
        self.assertEqual(count, 2)

    async def test_capture_retained_when_analysis_hits_quota(self):
        session = s.IntakeSession('photo', last_frame=b'ORIGINAL', last_frame_id='frame-1', last_frame_at=time.monotonic())
        updates = []
        async def publish(state): updates.append(state)
        fake = NS(aio=NS(models=NS(generate_content=AsyncMock(side_effect=QuotaError('private')))))
        with patch.object(s, '_client', return_value=fake):
            result = await s._pin_evidence_photo(session, {'claimant_description': 'Flood'}, publish)
        self.assertTrue(result['pinned'])
        self.assertFalse(result['analyzed'])
        photo = session.evidence_photos[0]
        self.assertEqual(base64.b64decode(photo['data_url'].split(',')[1]), b'ORIGINAL')
        self.assertEqual(photo['analysis_status'], 'failed')
        self.assertEqual(photo['authenticity_status'], 'uncertain')
        self.assertEqual(photo['document_types'], [])
        self.assertEqual(len(updates[0]['evidence_photos']), 1)

    async def test_evidence_quota_cooldown_also_protects_claim_workflow(self):
        session = s.IntakeSession('shared-quota', last_frame=b'ORIGINAL', last_frame_id='f', last_frame_at=time.monotonic())
        fake = NS(aio=NS(models=NS(generate_content=AsyncMock(side_effect=QuotaError()))))
        with patch.object(s, '_client', return_value=fake): await s._pin_evidence_photo(session, {})
        with patch.object(s, 'run_claim_workflow', new=AsyncMock()) as run:
            with self.assertRaises(RetryDeferred): await s._run_workflow_cached(session)
            run.assert_not_awaited()
        self.assertEqual(session.workflow_error['code'], 'provider_quota')

    async def test_repeated_capture_during_analysis_does_not_duplicate_provider_work(self):
        session = s.IntakeSession('concurrent-photo', last_frame=b'ORIGINAL', last_frame_id='f', last_frame_at=time.monotonic())
        started = asyncio.Event()
        release = asyncio.Event()
        async def model(**kwargs):
            started.set()
            await release.wait()
            return NS(text=json.dumps(dict(observation='Water', supports_claimant_description=False, document_types=['damage_photo'])))
        with patch.object(s, '_client', return_value=NS(aio=NS(models=NS(generate_content=model)))):
            first = asyncio.create_task(s._pin_evidence_photo(session, {}))
            await started.wait()
            second = await s._pin_evidence_photo(session, {})
            self.assertTrue(second['processing'])
            release.set()
            await first
        self.assertEqual(len(session.evidence_photos), 1)

    async def test_same_frame_does_not_create_duplicate_capture_or_analysis(self):
        session = s.IntakeSession('photo', last_frame=b'ORIGINAL', last_frame_id='frame-1', last_frame_at=time.monotonic())
        model = AsyncMock(return_value=NS(text=json.dumps(dict(observation='Visible water', supports_claimant_description=True, document_types=['damage_photo']))))
        fake = NS(aio=NS(models=NS(generate_content=model)))
        with patch.object(s, '_client', return_value=fake):
            first = await s._pin_evidence_photo(session, {'claimant_description': 'Water'})
            second = await s._pin_evidence_photo(session, {'claimant_description': 'Water'})
        self.assertTrue(first['confirmed'])
        self.assertTrue(second['reused'])
        self.assertEqual(len(session.evidence_photos), 1)
        model.assert_awaited_once()
        self.assertEqual(session.evidence_photos[0]['authenticity_status'], 'uncertain')

    async def test_failed_analysis_retry_uses_original_after_camera_stops(self):
        session = s.IntakeSession('retry', last_frame=b'ORIGINAL', last_frame_id='f', last_frame_at=time.monotonic())
        fake = NS(aio=NS(models=NS(generate_content=AsyncMock(side_effect=QuotaError()))))
        with patch.object(s, '_client', return_value=fake): await s._pin_evidence_photo(session, {})
        photo = session.evidence_photos[0]
        photo['retry_at'] = 0
        session.retry_at = 0
        s.set_camera_mode(session, False)
        async def model(**kwargs):
            self.assertEqual(kwargs['contents'][0].inline_data.data, b'ORIGINAL')
            return NS(text=json.dumps(dict(observation='Furniture damage', supports_claimant_description=False, document_types=['damage_photo'])))
        with patch.object(s, '_client', return_value=NS(aio=NS(models=NS(generate_content=model)))):
            result = await s._analyze_photo(session, photo, manual_retry=True)
        self.assertTrue(result['analyzed'])
        self.assertEqual(len(session.evidence_photos), 1)

    async def test_evidence_progress_updates_without_another_extraction_call(self):
        session = s.IntakeSession('evidence-progress', last_workflow=workflow(claim()), last_frame=b'ORIGINAL', last_frame_id='f', last_frame_at=time.monotonic())
        model = AsyncMock(return_value=NS(text=json.dumps(dict(observation='Visible damage', supports_claimant_description=False, document_types=['damage_photo']))))
        with patch.object(s, '_client', return_value=NS(aio=NS(models=NS(generate_content=model)))):
            await s._pin_evidence_photo(session, {})
        state = s._current_ui_state(session)
        self.assertEqual(state['progress'], 70)
        self.assertTrue(state['documents'][0]['already_provided'])
        self.assertFalse(state['claim_status']['ready_to_finalize'])

    async def test_evidence_cancellation_retains_original_for_retry(self):
        session = s.IntakeSession('cancel', last_frame=b'ORIGINAL', last_frame_at=time.monotonic())
        async def cancel(**kwargs): raise asyncio.CancelledError()
        with patch.object(s, '_client', return_value=NS(aio=NS(models=NS(generate_content=cancel)))):
            with self.assertRaises(asyncio.CancelledError): await s._pin_evidence_photo(session, {})
        self.assertEqual(session.evidence_photos[0]['analysis_status'], 'pending')
        self.assertEqual(len(session.evidence_photos), 1)

    async def test_deleted_session_rejects_partial_commit(self):
        session = s.IntakeSession('delete')
        async def run(*args, **kwargs):
            session.deleted = True
            await kwargs['on_extracted'](agent.build_workflow_state(claim()))
            return workflow(claim())
        with patch.object(s, 'run_claim_workflow', side_effect=run):
            with self.assertRaises(asyncio.CancelledError): await s._run_workflow_cached(session)
        self.assertIsNone(session.last_workflow)


class EndpointTests(unittest.TestCase):
    def setUp(self):
        from fastapi.testclient import TestClient
        s.sessions.clear()
        self.client = TestClient(s.app, base_url='http://127.0.0.1:4177')
        self.headers = {'Origin':'http://127.0.0.1:4177'}
        self.sid = self.client.post('/api/sessions', headers=self.headers).json()['session_id']
        self.session = s.sessions[self.sid]

    def tearDown(self):
        self.client.close()
        s.sessions.clear()

    def test_retry_endpoint_preserves_partial_state_on_quota(self):
        s.append_turn(self.session, 'Claimant', 'My name is Maya Singh.')
        async def run(*args, **kwargs):
            await kwargs['on_extracted'](agent.build_workflow_state(claim()))
            raise QuotaError('private key')
        with patch.object(s, 'run_claim_workflow', side_effect=run) as call:
            result = self.client.post(f'/api/sessions/{self.sid}/retry', headers=self.headers).json()
            retry = self.client.post(f'/api/sessions/{self.sid}/retry', headers=self.headers).json()
        self.assertEqual(call.await_count, 1)
        self.assertEqual(result['state']['fields']['claimant']['value'], 'Maya Singh')
        self.assertIn('usage limit', result['error'])
        self.assertGreater(retry['retry_after'], 0)
        self.assertNotIn('private key', json.dumps(result))

    def test_completed_retry_synchronizes_backend_and_ui(self):
        s.append_turn(self.session, 'Claimant', 'The incident was October 1.')
        with patch.object(s, 'run_claim_workflow', new=AsyncMock(return_value=workflow(claim(date_of_loss='2026-10-01')))):
            result = self.client.post(f'/api/sessions/{self.sid}/retry', headers=self.headers).json()
        self.assertTrue(result['state']['claim_status']['updated_in_session'])
        self.assertEqual(result['state']['fields']['date']['value'], '2026-10-01')
        self.assertEqual(self.session.last_workflow['normalized_claim']['date_of_loss'], '2026-10-01')

    def test_typed_fallback_records_claim_when_live_is_unavailable(self):
        with patch.object(s, 'run_claim_workflow', new=AsyncMock(return_value=workflow(claim()))) as run:
            first = self.client.post('/api/messages', headers=self.headers, json={'session_id':self.sid,'text':'My name is Maya Singh.','id':'typed-1'}).json()
            self.client.post('/api/messages', headers=self.headers, json={'session_id':self.sid,'text':'My name is Maya Singh.','id':'typed-1'})
        self.assertTrue(first['state']['claim_status']['updated_in_session'])
        self.assertEqual(run.await_count, 1)
        self.assertEqual(sum(t['id'] == 'typed-1' for t in self.session.transcript), 1)

    def test_typed_fallback_retains_conversation_on_extraction_quota(self):
        with patch.object(s, 'run_claim_workflow', new=AsyncMock(side_effect=QuotaError())):
            result = self.client.post('/api/messages', headers=self.headers, json={'session_id':self.sid,'text':'My name is Maya Singh.','id':'typed-1'}).json()
        self.assertIn('usage limit', result['error'])
        self.assertEqual(result['state']['transcript'][-1]['text'], 'My name is Maya Singh.')
        self.assertFalse(result['state']['claim_status']['updated_in_session'])

    def test_photo_retry_requires_owner(self):
        self.client.cookies.clear()
        response = self.client.post(f'/api/sessions/{self.sid}/evidence/photo/retry', headers=self.headers)
        self.assertEqual(response.status_code, 404)

    def test_http_failure_never_exposes_exception_payload(self):
        with patch.object(s, '_current_ui_state', side_effect=ValueError('secret API key and claimant')):
            response = self.client.get(f'/api/sessions/{self.sid}')
        self.assertEqual(response.status_code, 500)
        self.assertNotIn('secret API key', response.text)
        self.assertIn('incident_id', response.json())

    def test_worklet_is_served_as_javascript(self):
        response = self.client.get('/pcm-worklet.js')
        self.assertEqual(response.status_code, 200)
        self.assertIn('text/javascript', response.headers['content-type'])
        self.assertIn('claim-pcm-capture', response.text)


if __name__ == '__main__': unittest.main()
