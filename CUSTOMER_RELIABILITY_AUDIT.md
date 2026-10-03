# SmartClaimAI customer reliability follow-up — 2026-10-03

## Scope and evidence
Read the complete attached `Pasted text(1).txt`, current browser client, policy directory, failure classifier, HTTP middleware, claim workflow, photo analysis, Live tool/connection lifecycle, client tests, and existing full audit/recovery reports. The previous complete inspection is recorded in CURRENT_AUDIT.md; the provider recovery fixes are recorded in FAILURE_RECOVERY.md. No secrets, provider, database, layout, or deployment were changed.

The supplied messages are evidence of symptoms, not the exact exception from the user's Windows server. No new screenshots, original provider response, or Windows traceback accompanied this attachment. This environment has no configured .env/Gemini credentials. The exact cause of that particular connection interruption, temporary outage, and timeout is NOT VERIFIED. Existing sanitized server diagnostics retain incident ID, operation, category, exception class, HTTP status and stack locations without printing provider payloads or claimant information.

## Issue review

| Issue | Root cause / evidence | Classification | Fixed? | Tested? | Remaining action |
| --- | --- | --- | --- | --- | --- |
| Live interruption | Closing the upstream/browser connection terminates paired Live tasks; recoverable closes reconnect up to three times. Quota/access/model failures block automatic reconnect. Original run's exception unavailable. | Original cause NOT VERIFIED; controlled lifecycle verified | Existing lifecycle protections retained | Python/client and real local WS handshake/close/reconnect checks | Collect safe incident/category/status logs during the affected Windows run; verify real Gemini Live |
| Claim writer failure | Failure classification distinguishes 429 RESOURCE_EXHAUSTED, timeouts, 5xx/network, access/model and application errors. Failure pauses automatic updates; explicit retry is required. Original exception unavailable. | API limit if 429; otherwise requires logs | Existing recovery preserved; customer wording fixed | Controlled workflow/quota/state tests | Restore provider access/quota if affected, then select Retry claim update |
| Checklist at 0% | Transcript and normalized claim are separate. Failed extraction can leave no structured facts for progress; a transcript does not prove extraction. Real ADK Runner with controlled model output projects supplied facts into Python/UI state. | Expected while extraction pending; presentation defect fixed | Added update-pending label; existing partial extraction preservation retained | ADK/Python state tests and new client projection test | Verify live extraction with configured Gemini; do not mark unextracted facts collected |
| H0-51234 no match | No such record exists in POLICY_RECORDS; H0-44721 exists. | EXPECTED BEHAVIOR | No data change | Existing lookup tests and source inspection | Confirm the policy number; directory is mock data |
| Evidence failure | Original capture is retained before model analysis. A failed analysis is not a negative image assessment and does not establish authenticity. UI formerly conflated unassessed and unsupported images. | Presentation defect; original provider cause NOT VERIFIED | Photo captured / review pending; support not assessed yet; retry retained | Python original-byte/analysis retry tests; new client regression | Retry review when provider available; manually verify real camera and semantic image assessment |
| Microphone / AudioWorklet | getUserMedia permission/device errors are distinguished. Generic catch previously blamed AudioWorklet support even if module loading or another operation failed. | Verified error-classification defect; actual device cause NOT VERIFIED | Permission/device/support/general-start messages separated | Controlled worklet failure and cleanup tests | Test real microphone, secure origin and browser module request |
| Duplicate voice error | Repeated unsupported-start attempts appended new System turns. Pending flag prevents concurrent starts but does not deduplicate sequential attempts. | CODE BUG / customer presentation | One actionable notebook notice per scope; no service errors in chat | Repeated start regression | Repeat Talk with unsupported or denied microphone in real browser |
| AI timeout | Workflow, image analysis and WS connection have separate timeout paths. A TimeoutError does not prove quota; 429 is classified separately. No original traceback/latency available. | NOT VERIFIED for original run | No speculative timeout increase | Existing controlled failure tests | Capture operation/category/status; stop retrying if quota exhausted |
| False success/state | Backend draft, updated-in-session, finalized, durable_saved and submitted are distinct. Failure cannot finalize the packet. Prompt instructions prevent promises but live model compliance cannot be guaranteed by mocked tests. | Existing state safeguards; live spoken assurances NOT VERIFIED | Retained safeguards; customer notice explicitly says not submitted | State/finalization and client assertions | Compare live speech to normalized state; this demo has no durable claim persistence |
| Canonical architecture | IntakeSession owns transcript/revisions, evidence originals, policy lookup and workflow status. last_workflow holds validated normalized facts and derived workflow projections. Browser consumes sequenced snapshots and deduplicated events. | VERIFIED with controlled models | No competing extraction fallback added | Python state, ADK Runner, ordering/idempotency tests | Actual Gemini extraction and real browser acceptance |

## Source of truth

- Conversation: IntakeSession.transcript and accepted turn IDs. Browser pending typed messages are unacknowledged delivery state, not claim facts.
- Claim: validated normalized_state in last_workflow, plus extracted/current revision markers. Failed classification can preserve successfully validated extraction.
- Evidence: IntakeSession.evidence_photos stores original bytes/data URL, capture ID, analysis status and assessed support separately; camera_notes describes completed observations.
- Policy: lookup_policy result in session, sourced from the mock POLICY_RECORDS directory.
- Derived state: deterministic safety/coverage/missing facts/evidence checklist, progress, readiness and packet from validated workflow state.
- UI: _current_ui_state publishes fields/completion/progress/workflow error/readiness with a sequence. applyServerState rejects stale snapshots, acknowledges pending typed IDs and merges deduplicated events.
- No durable database or insurer submission exists. Server restart/session expiry can lose the draft. Download the draft packet/conversation for a local copy.

## Changes in this follow-up

Changed live_demo/app.js and tests/client-regressions.cjs; added this report and updated README/TEST_RESULTS and packaged evidence.

1. Service notices are retained as client notice records but excluded from the conversation rendering. Existing notebook displays one plain actionable notice per scope; repeated provider categories replace that notice rather than creating more chat errors.
2. Consolidated claim failure/pause warnings into one draft notice that never claims submission.
3. Team feed error/cancelled headlines use plain operation status instead of technical service diagnostics. Actual underlying operation status is still error/cancelled; backend diagnostics and retry gates are unchanged.
4. Failed/pending/processing photo analysis is labeled review pending and support not assessed. Completed unsupported analysis still shows that claim support is not established; authenticity remains explicitly unverified.
5. Progress includes update pending when facts have not finished processing; no guessed progress or facts.
6. Microphone failures distinguish permission, missing device, missing AudioWorklet and other startup failures. Repeated device notices are deduplicated. Successful microphone startup clears its notice.
7. An ended callback now checks microphone stream identity: an old stopped microphone cannot stop its replacement. Regression reproduced against the previous package.

No HTML/CSS layout change, .env change, model/provider change, MySQL or deployment.

## Exact test results

Before: packaged prior code — 110 Python passed (also rerun unchanged Python backend during this follow-up), 38 client passed, 7 avatar passed, 4 AudioWorklet passed: 159 total; 0 failures/errors/skips; 1 Starlette/httpx deprecation warning.

Reproduction: new client expectations run against previous packaged app.js — 36 passed / 8 failed. Six new tests reproduce customer diagnostic leakage, unassessed-image wording, duplicate microphone notices, misleading worklet error, stale microphone lifecycle and unlabeled pending progress. Two existing assertions were updated to the requested consolidated notice wording/count; their prior failures are presentation changes, not additional bugs.

After: 110 Python passed, 44 client passed, 7 avatar passed, 4 AudioWorklet passed: 165 total; 0 failures/errors/skips; 1 existing Starlette/httpx deprecation warning. JavaScript syntax, Python compile/import paths, pip check and git diff --check passed.

Local documented uvicorn command with --reload: 21/21 HTTP/WebSocket/static/session/error/draft download/origin/lifecycle checks passed. No live Gemini response is claimed by these smoke tests.

The restricted runner initially blocked socket creation with PermissionError errno 1 and caused TestClient startup to hang. The same tests and local server passed when executed with local sockets enabled. No application fix was made for this runner limitation.

## NOT VERIFIED / manual acceptance

1. Start the updated app from VS Code with the existing .env, open http://127.0.0.1:4177 and hard refresh (Ctrl+Shift+R).
2. Type fictional claimant details, a known test policy H0-44721, exact date, contact, location, damage and safety. After a successful claim update verify actual notebook/checklist facts; if unavailable verify update pending, no completion assurance and one actionable notice.
3. Compare H0-51234 (expected no match) and H0-44721 (known match); do not change mock data to force a match.
4. Allow microphone access: Talk/start/stop/start, interrupt speech, confirm no double playback. Deny access and repeat Talk: one permission notice, no repeated transcript error. Test microphone removal and reconnect. Physical devices were not available here.
5. Allow camera access: start/capture/stop/start; confirm camera light goes off on stop/end/new intake. Download original photo and compare it to the captured frame. A failed review must remain pending without calling the image invalid or authentic.
6. Temporarily interrupt the connection; verify bounded reconnect, media cleanup and typed fallback. New intake must not receive old session callbacks or media.
7. If safe logs report provider_quota/429, stop repeated attempts until quota resets. Resume with explicit Retry claim update/Retry analysis; verify latest retained conversation reaches structured state before finalizing. No configured Gemini access exists in this environment, so actual quota recovery, semantics, live voice and sketch are NOT VERIFIED.
8. Verify the latest packet includes processed facts, original evidence and conversation.txt. It must stay draft while extraction/readiness requirements fail. Do not describe download as insurer submission or durable server saving.

## Security and risk
Existing local-only host/origin and session-owner checks remain. No credentials were printed, copied or changed. Errors stay classified in sanitized server diagnostics. Browser state still includes safe error category/incident/status for troubleshooting; hiding the customer rendering is not an authorization boundary. This is a local demo, not an authenticated public claims service.

Residual risk: live model speech can still deviate from instructions; no live compliance claim is made. Quiet notices can be overlooked, so draft/pending state and explicit retry remain visible. The original Windows errors cannot be conclusively diagnosed without that run's safe server logs.
