# SmartClaimAI audit and reliability fixes

Reviewed upstream commit `4bf51ab` and all 21 original files in this app. Changes are confined to this app. The supplied `D:\AI-Projects\...` development copy is not remotely accessible; this package fixes the unmodified public source. Your local code and dependency versions still need comparison if they differ.

## Findings and confidence

There are both application failure-boundary problems and provider failures to handle. The supplied report describes `429 RESOURCE_EXHAUSTED`, which identifies a quota failure; no original server traceback or actual provider credentials were supplied. Therefore this audit does not claim the exact cause of each historical incident.

Reproduced code-level causes:

- `run_claim_workflow` previously published structured facts only after the whole graph completed. Successful extraction could be hidden by a later classification error. Tests now reproduce that later 429 and verify the extracted facts remain visible.
- `_pin_evidence_photo` previously created the photo record only after AI analysis succeeded. Analysis errors discarded original frames. Captures are now stored first, with separate analysis and authenticity metadata.
- `startLiveVoice` used the application's own deprecated `createScriptProcessor` call. It has been replaced with AudioWorklet.
- Typed input depended entirely on Live transport; its failure could also discard input. HTTP fallback records the same turn independently of Live, and extraction failures retain the conversation.
- Generic failures hid actionable diagnostic categories; there was no shared claim/photo quota cooldown or explicit backend completion acknowledgment.

Baseline was 55 Python and 25 JavaScript tests, all passing. Original test cases were preserved. The earlier numbers in your notes describe another revision.

## Issue-by-issue record

| Issue | File and function | Before / root cause | Fix and affected workflow | Validation |
| --- | --- | --- | --- | --- |
| 1. Claim update failure | `agent.run_claim_workflow`; `server._run_workflow_cached`, `live_voice.update` | Later graph failure hid successful normalization; opaque exceptions | Publish validated extraction immediately, preserve draft state, classify failures, resume the same extracted revision on retry | ADK event callback, classifier quota, retry-resume, cooldown tests |
| 2. Empty claim state | Same functions; `server.typed_message` | No structured commit until entire graph completed; no typed fallback | Backend commits validated extraction and publishes a versioned snapshot; HTTP records typed turns when Live fails | Partial publication, HTTP state synchronization, typed fallback tests |
| 3. Checklist/progress | `server._ui_state`; `policies.applicable_documents` | Missing safety/damage completion indicators; no immediate projection from successful evidence; medical documents required even after explicit denial of injury | Backend completion map for actual facts; progress remains required core fields plus applicable documents; independent safety/damage indicators; evidence projection updates immediately | Exact progress assertions, invalid date, no-injury auto checklist, evidence projection tests |
| 4. False save claims | `live_tools.SYSTEM_INSTRUCTION`; `server.claim_status`; tool responses | Understanding and saving had no explicit distinction | Backend acknowledgment reports in-memory update, durable saving=false, submission=false; prompts require acknowledgment | Completion status and instruction contract tests |
| 5. Premature completion | `server.finalize_packet`; `live_tools.tool_declarations` | No deterministic finalization tool | Refuse incomplete/stale/non-ready packets; finalization is tied to the exact current revision | Incomplete refusal, complete acceptance, correction invalidation tests |
| 6. Corrections/short answers | `server.append_turn`, `_run_workflow_cached`; `app.applyServerState` | Existing role-labeled context/revision protection did not cover intermediate publication or reordered browser snapshots | Preserve context and IDs; reject stale partial/full extraction and old UI sequence; newer correction invalidates finalization | Correction race, distinct short-answer IDs, snapshot ordering tests; actual semantic understanding needs live acceptance |
| 7. Evidence failure | `server._pin_evidence_photo`, `_analyze_photo`, `_refresh_evidence_projection` | Original retained only after analysis; repeats could duplicate work | Freeze/register original before provider calls; retain failed/cancelled captures; retry exact stored bytes; deduplicate an in-flight frame; project received document types without another model call | Frozen frame, quota, cancellation, retry, concurrent capture and progress tests |
| 8. Camera lifecycle | `app.startCamera`, `stopCamera`, `sendFrame`, `renderPinboard` | Permission races, stale callbacks, and pinboard render keyed only by image ID | Guard generations; release late devices; prevent recursive stop; respect video readiness/backpressure; rerender analysis changes; friendly permission/unavailable messages | Original camera tests plus delayed permission, metadata refresh tests |
| 9. Voice/duplicates | `app.startLiveVoice`, `upsertStreamingTurn`, `connectLive`; `server.live_voice` | Delayed permissions and duplicate/reordered transport events; partial speech could disappear on disconnect | Release stale devices, deduplicate event IDs, prevent finalized turns reopening, preserve pending speech on disconnect, keep user turn IDs for retry | Media replay, late partial, microphone lifecycle, interruption and existing live-turn tests |
| 10. ScriptProcessor warning | `app.startLiveVoice`; new `pcm-worklet.js` | Own deprecated processing node | AudioWorklet continuously resamples to 16 kHz PCM16 in 20 ms packets, mutes microphone output, and cleans its port | Fractional phase continuity, sample rate/clipping, stop and microphone integration tests |
| 11. WebSocket/background failures | `server.live_voice`, `_run_workflow_cached`, `discard_session`; `app.connectLive` | Closed-socket publication, cancellation during extraction, and incomplete reconnect recovery | Guard connection identity, cancel tracked work, retain partial transcript, recover one unfinished update without a dead socket, bounded reconnect, preserve typed IDs | Original transport/cancellation tests, revision and lifecycle tests; recovery needs live acceptance |
| 12. Quota errors | New `live_demo.failures`; server workflow/photo handling | Repeated provider attempts without useful diagnostics | Friendly quota messages, shared cooldown, explicit retry, no repeated extraction for an unchanged validated revision | Quota mapping, callback failure, shared cooldown, HTTP retry tests |
| 13. Technical messages | `failures.log_failure`; server error boundaries; `live_tools.tool_headline`; browser messages | Tool names in normal errors; exception payloads could contain secrets | Friendly error contract; internal logs retain category/status/class/stack locations and incident ID, without exception body, arguments, locals, images or dialogue | Secret-bearing exception/log and HTTP boundary tests |
| 14. Single source of truth | `IntakeSession.last_workflow`, transcript, revision; `_state_from_workflow` | Whole graph output and derived aliases became inconsistent on failure | Canonical backend transcript/capture registry plus last validated workflow snapshot; aliases/UI are projections; revisions control publication/cache/finalization | Partial/full synchronization and correction tests |
| 15. Authenticity | Camera records, `schemas` status contracts, packet export | Visual support terminology implied verification | Separate source_kind, analysis_status, visual_support and authenticity_status. Original captures are uncertain, illustrations not applicable. No authenticity verification is performed | Metadata and original-byte tests; packet exports label visual support separately |
| 16. Regression preservation | All original tests plus reliability/client/worklet tests | Failure boundaries were untested | Preserve original suites and add controlled failure/race tests | See results below |

## Canonical state and meaning of acknowledgment

`IntakeSession.transcript` holds accepted, role-labeled turns with unique IDs. `evidence_photos` holds original captured bytes and analysis metadata. `last_workflow` is the authoritative validated structured snapshot. `normalized_claim` and `classification` remain derived compatibility projections; frontend copies never decide completion or fake progress.

Only the server capture registry can mark a document received. A claimant saying they possess a photo means available, not received. An AI sketch never satisfies photographic evidence. Successful visual analysis determines supported content, not authenticity.

A normalized snapshot is published before classification. If later processing fails, facts stay visible with draft/pending status; full-packet readiness is false. If extraction itself fails, the transcript stays available but no fabricated structured facts are created. A same-revision retry can skip repeated normalization. New dialogue or camera facts require fresh processing.

The graph key equals the intake revision only after full success. Backend `claim_status` distinguishes collected, extracted, validated, updated_in_session, ready_to_finalize, and finalized. `durably_saved` and `submitted` are always false. Finalization is a local packet acknowledgment, never an insurer submission.

Progress retains the existing stable contract: six required core fields plus the applicable evidence checklist. Safety and damage have separate completion indicators rather than changing the denominator mid-conversation. Exact date validation can block completion even if the model supplies a non-empty string. Deterministic emergency routing also promotes packet severity to urgent.

## Validation results

Final results: **85 Python tests, 32 client tests, 7 avatar-player tests, and 4 AudioWorklet tests passed (128 total)**. Results and dependency versions are recorded in `TEST_RESULTS.txt`. Baseline: 55 Python tests + 18 client tests + 7 avatar-player tests. All original cases remain. New tests cover extraction publication, failure classification, original evidence retention, corrections, finalization refusal, exact backend progress, retry/cooldown, HTTP fallback, duplicate IDs, stale snapshots, device lifecycle and continuous audio resampling.

Provider responses, browser primitives and devices are controlled fixtures. Passing these tests is not proof that the actual Gemini model understands every contextual short reply or that a physical microphone/camera works on every browser.

## Remaining acceptance limits

- No access to your real API key, Google Cloud ADC, physical devices, or original error traceback. Actual model availability, credentials, quota resets, live audio/video, avatar playback and provider timing need the checks in `APPLY_FIXES.md`.
- Natural-language Gemini speech is governed by stronger instructions and backend acknowledgments; prompts cannot mathematically guarantee that every spoken sentence will comply. Backend finalization and packet readiness are deterministic. Observe real responses during acceptance testing.
- Duplicate identified transport events/turn retries are handled. The provider supplies no stable identity for every audio chunk or incremental transcription fragment; identical bytes or repeated words cannot safely be discarded merely because their content matches. Genuine repeated model speech still needs live investigation if observed.
- This app still stores data in memory only. No MySQL or durable database was introduced. Restart/expiry/reset loses the intake, so download the packet.
- Camera evidence capture is supported. No uploaded-evidence UI was added; source contracts reserve that distinct category for future work. No authenticity verifier exists.
- Only one recovery update and bounded connection retries are attempted; a quota error requires cooldown and possibly account/quota changes. Retry never guarantees success.
- One upstream test-client deprecation warning appears with the tested dependency versions; the tests pass. It concerns Starlette/httpx, not the removed ScriptProcessor warning.

## Files changed

`agent.py`, `schemas.py`, `policies.py`, `live_demo/server.py`, `live_demo/live_tools.py`, `live_demo/app.js`, `live_demo/index.html`, `.env.example`, `README.md`, `tests/client-regressions.cjs`.

Added: `live_demo/failures.py`, `live_demo/pcm-worklet.js`, `tests/test_reliability.py`, `tests/audio-worklet.cjs`, `requirements-dev.txt`, `APPLY_FIXES.md`, `AUDIT.md`, `TEST_RESULTS.txt`.

No CSS redesign, database, alternative AI framework, RAG, deployment or final GitHub repository creation was performed. A fixes branch and portable patch are prepared for an existing authorized repository.
