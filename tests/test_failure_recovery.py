"""Failure episodes retain data and wait for an explicit retry, without provider loops."""
import asyncio
import io
import json
import time
import unittest
import zipfile
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, patch
from fastapi.testclient import TestClient
from live_demo import server as s
from live_demo.live_tools import SYSTEM_INSTRUCTION
from test_regressions import claim, workflow
from test_reliability import QuotaError

class RecoveryTests(unittest.IsolatedAsyncioTestCase):
    async def test_new_turn_after_cooldown_does_not_restart_failed_provider(self):
        session=s.IntakeSession('pause')
        s.append_turn(session,'Claimant','Initial facts')
        with patch.object(s,'run_claim_workflow',new=AsyncMock(side_effect=QuotaError())) as model:
            with self.assertRaises(QuotaError): await s._run_workflow_cached(session)
            session.retry_at=0
            s.append_turn(session,'Claimant','Corrected date October 3')
            with self.assertRaises(s.RetryDeferred): await s._run_workflow_cached(session)
            self.assertEqual(model.await_count,1)
        self.assertEqual(len(session.transcript),2)

    async def test_explicit_retry_resumes_latest_transcript_once(self):
        session=s.IntakeSession('resume')
        s.append_turn(session,'Claimant','Initial facts')
        with patch.object(s,'run_claim_workflow',new=AsyncMock(side_effect=QuotaError())):
            with self.assertRaises(QuotaError): await s._run_workflow_cached(session)
        session.retry_at=0
        s.append_turn(session,'Claimant','Latest contact correction')
        with patch.object(s,'run_claim_workflow',new=AsyncMock(return_value=workflow(claim()))) as model:
            await s._run_workflow_cached(session,manual_retry=True)
            await s._run_workflow_cached(session)
            self.assertEqual(model.await_count,1)
            self.assertIn('Latest contact correction',model.call_args.args[0])
        self.assertFalse(session.updates_paused)

    async def test_explicit_retry_cannot_bypass_cooldown(self):
        session=s.IntakeSession('cooldown')
        with patch.object(s,'run_claim_workflow',new=AsyncMock(side_effect=QuotaError())) as model:
            with self.assertRaises(QuotaError): await s._run_workflow_cached(session)
            with self.assertRaises(s.RetryDeferred): await s._run_workflow_cached(session,manual_retry=True)
            self.assertEqual(model.await_count,1)

    async def test_paused_photo_capture_retains_original_without_model_call(self):
        session=s.IntakeSession('photo',last_frame=b'ORIGINAL',last_frame_id='frame',last_frame_at=time.monotonic())
        model=AsyncMock(side_effect=QuotaError())
        with patch.object(s,'_client',return_value=NS(aio=NS(models=NS(generate_content=model)))):
            await s._pin_evidence_photo(session,{})
            session.retry_at=0
            session.last_frame_id='second'
            await s._pin_evidence_photo(session,{})
        self.assertEqual(model.await_count,1)
        self.assertEqual(len(session.evidence_photos),2)

    async def test_sketch_is_not_requested_during_shared_provider_pause(self):
        session=s.IntakeSession('sketch')
        session.updates_paused=True
        session.retry_failure=s.classify_failure(QuotaError())
        with patch.object(s,'_client') as client:
            result=await s._draw_incident_sketch(session,{'scene_description':'Flooded hall'})
        self.assertFalse(result['sketched'])
        client.assert_not_called()

    async def test_live_turns_during_pause_emit_one_error_and_make_one_provider_attempt(self):
        session=s.IntakeSession('wire-pause',owner='owner')
        s.sessions[session.session_id]=session
        self.addCleanup(s.sessions.pop,session.session_id,None)
        sent=[]; failed=asyncio.Event(); second_done=asyncio.Event()
        class WS:
            headers={'host':'127.0.0.1:4177','origin':'http://127.0.0.1:4177'}
            client=NS(host='127.0.0.1');url=NS(scheme='ws');cookies={'intake_owner':'owner'};query_params={'session_id':session.session_id}
            def __init__(self): self.index=0
            async def accept(self): pass
            async def close(self,**kwargs): pass
            async def send_json(self,payload):
                sent.append(payload)
                if payload['type']=='error': failed.set()
                if payload['type']=='processing' and not payload['active'] and session.revision==2: second_done.set()
            async def receive_text(self):
                self.index+=1
                if self.index==1: return json.dumps(dict(type='text',text='Initial claim',id='first'))
                if self.index==2:
                    await failed.wait();session.retry_at=0
                    return json.dumps(dict(type='text',text='Date correction',id='second'))
                await second_done.wait()
                return json.dumps(dict(type='close'))
        class Live:
            async def send_client_content(self,**kwargs): pass
            async def receive(self):
                await asyncio.Event().wait()
                yield None
        class Connection:
            async def __aenter__(self): return Live()
            async def __aexit__(self,*args): pass
        fake=NS(aio=NS(live=NS(connect=lambda **kwargs:Connection())))
        with patch.object(s,'_has_api_key',return_value=True),patch.object(s,'_live_client',return_value=fake),patch.object(s,'run_claim_workflow',new=AsyncMock(side_effect=QuotaError())) as model:
            await asyncio.wait_for(s.live_voice(WS()),2)
        self.assertEqual(model.await_count,1)
        self.assertEqual(len([m for m in sent if m['type']=='error']),1)
        self.assertEqual(len(session.transcript),2)
        self.assertFalse(s.claim_status(session)['updated_in_session'])

    async def test_repeated_live_finalization_during_pause_returns_blockers_without_provider(self):
        session=s.IntakeSession('wire-finalize',owner='owner',last_workflow=workflow(claim(contact_method='not specified')),last_workflow_key='old')
        session.updates_paused=True;session.retry_failure=s.classify_failure(QuotaError())
        s.sessions[session.session_id]=session
        self.addCleanup(s.sessions.pop,session.session_id,None)
        delivered=asyncio.Event();results=[]
        class WS:
            headers={'host':'127.0.0.1:4177','origin':'http://127.0.0.1:4177'}
            client=NS(host='127.0.0.1');url=NS(scheme='ws');cookies={'intake_owner':'owner'};query_params={'session_id':session.session_id}
            async def accept(self): pass
            async def close(self,**kwargs): pass
            async def send_json(self,payload): pass
            async def receive_text(self): await delivered.wait();return json.dumps(dict(type='close'))
        class Live:
            async def send_client_content(self,**kwargs): pass
            async def send_tool_response(self,**kwargs):
                results.extend(r.response for r in kwargs['function_responses'])
                if len(results)==2: delivered.set()
            async def receive(self):
                yield NS(tool_call=NS(function_calls=[NS(id='f1',name='finalize_claim_packet',args={}),NS(id='f2',name='finalize_claim_packet',args={})]),tool_call_cancellation=None,server_content=None)
                await asyncio.Event().wait()
        class Connection:
            async def __aenter__(self): return Live()
            async def __aexit__(self,*args): pass
        fake=NS(aio=NS(live=NS(connect=lambda **kwargs:Connection())))
        with patch.object(s,'_has_api_key',return_value=True),patch.object(s,'_live_client',return_value=fake),patch.object(s,'run_claim_workflow',new=AsyncMock()) as model:
            await asyncio.wait_for(s.live_voice(WS()),2)
        model.assert_not_awaited()
        self.assertEqual(len(results),2)
        for result in results:
            self.assertFalse(result['finalized'])
            self.assertIn('contact_method',result['missing_information'])
        self.assertTrue(all(item['phase']=='error' for item in session.tool_activity))

class RecoveryStateTests(unittest.TestCase):
    def test_paused_finalization_does_not_reask_already_spoken_contact(self):
        session=s.IntakeSession('pending-contact',last_workflow=workflow(claim(contact_method='not specified')),last_workflow_key='0')
        s.append_turn(session,'Claimant','Contact maya@example.com')
        session.updates_paused=True
        result=s.finalize_packet(session)
        self.assertTrue(result['blockers_are_from_previous_revision'])
        self.assertIn('Retry claim update',result['next_question'])
        self.assertNotIn('phone',result['next_question'])

    def test_finalization_reports_actual_blockers_and_no_future_promise(self):
        session=s.IntakeSession('draft',last_workflow=workflow(claim(contact_method='not specified')),last_workflow_key='0')
        result=s.finalize_packet(session)
        self.assertFalse(result['finalized'])
        self.assertIn('contact_method',result['missing_information'])
        self.assertFalse(result['will_retry_automatically'])
        self.assertIn('phone',result['next_question'])

    def test_live_instructions_require_readiness_and_no_notification_promises(self):
        self.assertIn('Never offer finalization while ready_to_finalize is false',SYSTEM_INSTRUCTION)
        self.assertIn('There is no automatic later finalization or notification service',SYSTEM_INSTRUCTION)

    def test_failed_extraction_packet_preserves_unprocessed_dialogue(self):
        with TestClient(s.app,base_url='http://127.0.0.1:4177') as client:
            headers={'Origin':'http://127.0.0.1:4177'}
            sid=client.post('/api/sessions',headers=headers).json()['session_id']
            with patch.object(s,'run_claim_workflow',new=AsyncMock(side_effect=QuotaError())):
                client.post('/api/messages',headers=headers,json={'session_id':sid,'text':'Date October 3; contact maya@example.com','id':'unprocessed'})
            packet=client.get('/api/sessions/'+sid+'/packet')
            with zipfile.ZipFile(io.BytesIO(packet.content)) as archive:
                self.assertIn('Date October 3; contact maya@example.com',archive.read('conversation.txt').decode())
                self.assertIn('Latest conversation has not been fully processed',archive.read('claim.md').decode())

if __name__=='__main__': unittest.main()
