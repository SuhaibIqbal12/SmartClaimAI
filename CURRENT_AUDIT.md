# SmartClaimAI current-worktree engineering audit

Date: 2026-10-03. Scope: existing `voice_ai_agents/insurance_claim_live_agent_team` on branch `fix/smartclaim-reliability`, starting at `b1c65d9`. This audit builds on the existing reliability patch. It does not repeat the original upstream baseline as the current baseline. No UI redesign, database, deployment, repository upload, or credential-file changes were performed.

## Architecture and source of truth

Browser `app.js` sends typed turns and PCM16 audio/camera JPEGs over `/ws/live`. FastAPI owns intake sessions, transcripts, revision counters, frozen captures and background tasks. Gemini Live supplies conversational output and invokes background tools. `/api/messages` independently accepts typed turns when Live fails.

`sync_claim_packet` finalizes pending claimant speech and shares a revision-cached update task. `agent.run_claim_workflow` uses the real ADK sequential graph: normalization -> required-field validation -> classification -> coverage/evidence rules -> document checklist -> safety/fraud gate -> packet. Validated normalization is published before classification. The server stores the validated snapshot in `last_workflow`; compatibility aliases and browser state are projections. Revisions reject superseded results. Only captured server evidence may mint received-document records. Camera observations enter subsequent extraction as untrusted content.

Progress is six core intake fields plus applicable documents. Damage and safety have explicit completion flags. Packet finalization requires the exact current revision and ready-for-adjuster routing. State, photos and the finalization acknowledgment are held in memory; durable saving and insurer submission remain false. Downloads contain claim Markdown, an evidence manifest, originals, and any separately labeled generated sketch.

## Files inspected

Read `README.md`, `AUDIT.md`, `APPLY_FIXES.md`, `TEST_RESULTS.txt`, both requirements files, `agent.py`, `schemas.py`, `policies.py`, `policy_directory.py`, `examples.py`, and `__init__.py`. Read `live_demo/server.py`, `live_tools.py`, `failures.py`, `app.js`, `avatar.js`, `pcm-worklet.js`, `index.html`, and `styles.css`. Read all four original Python suites and all three JavaScript suites. Reviewed new `tests/test_audit.py`, the current Git diff, tracked-file credential patterns and environment-presence metadata. The notebook PNG is a static documentation illustration, not executable code. No real `.env` exists in this worktree, and no real API key was read or printed.

## Fresh baseline and final results

| Suite | Before passed | Before failed/errors/skipped | After passed | After failed/errors/skipped |
| --- | ---: | --- | ---: | --- |
| Python unittest | 85 | 0 / 0 / 0 | 99 | 0 / 0 / 0 |
| JavaScript client | 32 | 0 / 0 / 0 | 36 | 0 / 0 / 0 |
| Avatar player | 7 | 0 / 0 / 0 | 7 | 0 / 0 / 0 |
| AudioWorklet | 4 | 0 / 0 / 0 | 4 | 0 / 0 / 0 |
| Total | 128 | 0 / 0 / 0 | 146 | 0 / 0 / 0 |

One Starlette/httpx deprecation warning appears in both full Python runs. No JavaScript warnings were emitted. Expected controlled-failure incident logs are test fixtures, not failed tests. All original cases remain. One existing ADK test now supplies an isolated dummy credential because the new preflight guard correctly rejects an unconfigured environment; its model runner is still controlled and makes no network request.

Initial new audit regressions reproduced failures despite the green existing baseline: 8 Python test methods yielded 13 failed assertions/subtests and one error (missing notebook field); the four new client tests each failed. Subsequent security and interrupted-publication tests also failed before fixes. Raw fictional-fixture tracebacks and successive verification logs are in `audit_evidence/`. The runtime SDK initialization failure was observed separately in the real server logs.

## FIXED: reproduced problems, causes and smallest changes

| # | Problem and responsible path | Root cause / reproduction | Change and verification |
| --- | --- | --- | --- |
| 1 | Packet dropped structured facts: `policies.build_claim_intake_packet` | Markdown used a short summary; policy, contact, reporting date, incident time, full description, damage and safety were absent. Exact-value assertions failed. | Added collected-facts section. Exact-value checks and real ADK graph integration now pass. |
| 2 | Time and damage absent from notebook: `server._ui_state`, `app.buildNotes` | Schema had facts but server fields and rendered notes omitted them. `KeyError: incidentTime` and client visibility assertions reproduced. | Added fields and text rows within existing notebook; no layout/CSS changes. Backend and client checks pass. |
| 3 | Reporting-date error reduced incident-date completion: `_ui_state` | Broad substring `date` treated invalid reported date as invalid loss date. Expected 60% instead of 50%; completion assertion failed. | Scope loss-date blockers to date-of-loss validation; unrelated report date still blocks validation. Regression passes. |
| 4 | Empty intake falsely claimed extraction: `_events` | Unconditionally appended Gemini extraction success during initial state construction. | Require actual extracted revision before appending extraction success. Empty-state test passes. |
| 5 | Generic incident labeled a police report: `_find_report` | Word `incident` alone marked the report field complete. | Removed generic trigger while retaining report/police/case-number matching. Regression passes. This remains a text heuristic, not a validated report-number parser. |
| 6 | Concurrent photo retries made two provider calls: `retry_evidence` | Both requests checked status before waiting on workflow lock; second repeated analysis after first finished. Test observed 2 calls and duplicate notes. | Recheck status/deletion inside lock. Concurrent test now observes exactly one analysis. |
| 7 | Reset left HTTP photo analysis running: `_analyze_photo` | HTTP analysis was absent from session task tracking, unlike Live tool work. Test observed pending task after reset. | Track current analysis task with ownership-aware finally cleanup. Reset cancels it; regression passes. |
| 8 | Replayed HTTP turn hid update failure: `typed_message` | Duplicate-ID response returned state without the recorded error. Assertion observed None rather than quota message. | Preserve workflow error in idempotent response without repeating extraction. Test and real missing-key HTTP replay pass. |
| 9 | Lost HTTP response created duplicate turn ID: `sendClaimantTurn` | Fallback ID was not retained before request; a lost response caused another ID on retry. | Retain ID before HTTP call, clear after acknowledged success. Controlled response-loss test uses identical ID across retries. |
| 10 | HTTP fallback left writing indicator active: `sendClaimantTurn` | Processing flag was not cleared in HTTP completion/failure paths. | Clear flag and render after fallback; regression passes. |
| 11 | Old camera ended event stopped new camera: `startCamera` | Callback referenced global stopCamera without checking stream identity. Late event nulled new stream. | Check current stream equals callback's stream. Late-event regression passes. |
| 12 | Chunked HTTP bypassed request-size limit: `local_access` | Only Content-Length was checked. A >20 KB streamed API request returned 200 instead of 413. | Bound actual received stream at existing 16 KB limit before replay to route parsing. Oversize and small streamed JSON tests pass. |
| 13 | Capture publication failure left photo permanently processing: `_pin_evidence_photo` | Socket callback failed before analysis started; retry skipped processing records. | Mark original pending on callback exception/cancellation and re-raise. Original bytes remain retryable; regression passes. |
| 14 | Missing credentials caused unhandled SDK cleanup failure: `agent.run_claim_workflow` | Lazy SDK construction raised ValueError, then BaseApiClient.aclose raised AttributeError for missing `_async_httpx_client`. | Early missing-credentials exception before Runner/SDK construction, classified as provider_access. Vertex credential mode remains supported. Guard test and repeat real smoke run pass; no unhandled task error remains in final server log. |

The client test runner now reports every test failure and returns nonzero instead of aborting after the first failed case. No assertion was removed to make the suites green.

## VERIFIED WORKING: scope of evidence

The actual ADK Runner and deterministic nodes were exercised with only the model-output producer controlled. Assertions verified claimant name, policy number, contact, incident/reporting dates, time, location, full description, damage and structured safety facts in Python normalized state. Registered capture IDs propagated to the exact document checklist, and those facts reached packet Markdown. A controlled classifier quota exception after validation preserved published facts. These checks prove graph/state integration for those fixtures, not natural-language extraction accuracy.

The unchanged and expanded suites cover correction races, shared workflow caching, provider cooldown, exact original capture bytes, cancellation, evidence projection, available-versus-received documents, incomplete finalization refusal, owner/origin restrictions, transcript IDs, duplicate media event IDs, interruption, late permissions, backpressure, reconnect identity, AudioWorklet resampling and avatar fragment handling.

Started FastAPI using the documented uvicorn command with reload, loopback host and port 4177. The final real server run passed 21 runtime checks: six frontend/static routes, health, session creation, HTTP turn retention, visible missing-key failure, failure-preserving HTTP replay, draft ZIP, three source/secret route rejections, hostile origin rejection, two independent WebSocket handshake/error/close cycles, hostile WebSocket origin rejection, reset and inaccessible deleted intake. Initial standalone smoke attempts could not reach the separately launched process in this execution environment; launching server and client together resolved that test-environment boundary.

Python compile/import checks, three browser JavaScript syntax checks, `pip check`, and `git diff --check` pass. No deprecated ScriptProcessor call remains. Tested versions: Python 3.12.14; google-adk 2.11.0; google-genai 2.28.0; FastAPI 0.141.1; Starlette 1.7.0; uvicorn 0.54.0; Pydantic 2.13.5; httpx 0.28.1; Node 24.19.0.

## STILL FAILING

No failures remain in the executed automated suites or final runtime smoke checks. The test-client deprecation warning remains; changing the SDK/test transport stack solely to silence it was outside these reliability fixes. Live claim extraction cannot run here because credentials are absent. That is a configuration blocker, not demonstrated Gemini quota exhaustion or a failed deterministic workflow.

## NOT VERIFIED

Actual Gemini Live connection, extraction/classification/photo semantics, configured model availability, sketch generation, ADC/avatar provider access, full provider-backed reconnect, real browser rendering and physical microphone/camera playback are not verified. Browser automation was attempted; the remote cloud browser returned `net::ERR_BLOCKED_BY_CLIENT` for localhost. HTTP serving success must not be interpreted as proof of browser execution. No physical device access was available.

The exact cause of the user's historical sync_claim_packet incidents remains not verified because their original provider traceback and local environment are unavailable. Reproduced quota failures are controlled 429 RESOURCE_EXHAUSTED fixtures. The actual runtime failure here was missing credentials. No real quota error was observed and no repeated Gemini requests were attempted.

## BLOCKED BY GEMINI/API QUOTA

No confirmed quota block in this environment: no configured API credentials exist. Quota classification, retention, cooldown and bounded connection retry are verified with controlled failures only. Actual account quota and reset behavior require live acceptance.

## REQUIRES MANUAL TESTING

1. On your machine start with the README command and your existing private configuration. Open localhost in Chrome; verify initial intake is 0% and does not claim extraction success.
2. Type this fictional home claim: Maya Singh, H0-44721, maya@example.com, loss October 1 2026 at 10:40 AM, basement at a fictional test location, sump pump overflow, sofa soaked, nobody hurt. Check Python/UI facts, time/damage notebook rows, and missing document checklist. Download and inspect exact facts in claim.md.
3. Correct the date and location while an update runs. Only latest facts should become current. An invalid reporting date should remain a blocker without erasing a valid incident date. Repeat contextual short replies and check actual model interpretation.
4. Deny microphone permission and type; then allow it and start/stop five times. Confirm recording indicator clears, no feedback occurs, and browser device use ends. Interrupt a spoken response and ensure canceled audio does not resume.
5. Start camera, capture visible damage, stop, restart and disconnect/reconnect. Confirm browser camera use ends and old callbacks do not stop a newer capture. New intake must release both devices. Reenable media explicitly after reconnect.
6. If a real provider failure occurs, retain the error category/incident ID privately. Confirm conversation and original photo remain; failure must not claim session update/finalization. Wait for cooldown, retry once, and verify exact original bytes in packet. Do not deliberately exhaust quota.
7. Interrupt network access during a typed request; retry the same message and check one turn, one ID, retained error state and cleared busy indicator. Reconnect must preserve the same intake.
8. Ask to finalize an incomplete packet: backend must refuse. With complete applicable facts/documents and ready routing, finalize and download. Correcting a fact must invalidate finalization. Nothing is submitted to an insurer.
9. If avatar is configured, verify real MP4 playback, autoplay recovery, barge-in, voice fallback and resource release separately. Repeat relevant checks in another intended browser.

## Security, performance and remaining risks

No credential-pattern matches were found in inspected tracked source, no `.env` is tracked, and the current worktree contains no `.env`. Safe logs omit exception bodies and claimant dialogue. Local-only peer/Host checks, same-origin rules, owner cookie and per-intake ownership remain intact. HTTP requests now enforce actual byte limits; WebSocket media/JSON limits, per-input rate windows, transcript/session/photo ceilings and TTL cleanup remain. Static routes do not expose Python source or credentials; download names are server-generated. API/static responses retain no-store behavior.

This is a local demo, not production authorization or encrypted durable storage. The downloaded packet intentionally contains supplied claim/contact/safety facts; treat it as private. The packet completeness fix therefore increases intended detail in the owner-only download. Prompt guards do not guarantee every model sentence; image visual support does not establish authenticity. Report-number display still uses a heuristic. Broad dependency ranges mean other installed versions are not established by this run; no vulnerability-database certification was performed. Harmless unused helpers/locals/imports were left untouched rather than doing unrelated cleanup.

The bounded request replay uses Starlette's cached `_body` mechanism, inspected in the installed version and covered by both small streamed parsing and oversize rejection tests. Recheck that contract on dependency upgrades. Media/provider timing beyond controlled fixtures still needs acceptance. Memory storage and expiry behavior are unchanged; download before reset/restart. No new external service, background poller, database or deployment was introduced.

## Changed files and evidence

Application changes: `agent.py`, `policies.py`, `live_demo/server.py`, `live_demo/app.js`. Tests: new `tests/test_audit.py`, expanded `tests/client-regressions.cjs`, and the credential fixture in `tests/test_reliability.py`. Documentation: this report, README reference, refreshed TEST_RESULTS.txt and local `audit_evidence/` traces/scripts/logs. Existing UI structure, CSS, models, requirements, schemas, API key and .env settings remain unchanged.

Final test commands are the four commands in README. Evidence: `audit_evidence/final-python.txt`, `final-client.txt`, `final-avatar.txt`, `final-audio-worklet.txt`, `runtime-smoke.txt`, and `server-startup.txt`. Prior reproductions are retained separately, including expected failure tracebacks with fictional data only. Changes remain in the existing worktree for review; nothing was pushed or deployed.
