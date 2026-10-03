# Transcript failure recovery patch

This follow-up addresses the user's observed repeated provider notices, premature completion offers, and incomplete structured facts during quota failures. Changes remain in the existing SmartClaimAI app. No API key, .env, layout/CSS, database, or deployment settings were modified.

## Behavior changes

- After a provider failure, expensive automatic claim/photo/sketch operations pause, including after the short cooldown expires. New conversation turns remain accepted. The claimant explicitly resumes via Retry claim update or Retry analysis; retries cannot bypass cooldown.
- Server Live updates emit one failure notice per category in a failure episode. Browser WS, HTTP fallback and explicit retry notices are deduplicated. A successful claim update or new intake resets notice tracking.
- sync_claim_packet failure returns backend draft status, actual pending blockers and instructions rather than an invented success. Finalization during a pause returns the draft refusal without starting another workflow. Refused finalization is shown as an error/refusal rather than a green success.
- Blockers from an earlier extraction are labeled as an older revision. During a provider pause, next_question asks for explicit retry rather than asking again for contact/date values already supplied but unprocessed.
- Live instructions forbid offering finalization before readiness, secure-storage claims, fabricated traffic explanations, and promises of later notification/finalization. They require clarification of ambiguous dates/contact readings and preserve the established language. These are model instructions, not proof that every actual spoken sentence complies.
- Draft ZIPs now include conversation.txt with every accepted backend turn. claim.md warns when the latest conversation has not been fully processed. Photos still retain their exact captured bytes even if analysis cannot run. No guessed structured facts are inserted to make the checklist green.
- The call-ended label says conversation retained in this session, avoiding an implication of durable saving.

## Exact verification

Before this follow-up: Python 99, client 36, avatar 7, AudioWorklet 4 = 146 passed. Added failure-recovery tests reproduced 2 failures/6 errors, and two new client tests reproduced failures before implementation. Their fixtures contain no real claimant information or credentials.

After: Python 110 passed; client 38 passed; avatar 7 passed; AudioWorklet 4 passed = 159 automated tests passed, 0 failed, 0 errors, 0 skipped. One existing Starlette/httpx deprecation warning remains. All original assertions remain; earlier explicit-retry tests now call the explicit manual retry path to match the new contract.

Two Live-handler integration tests use controlled provider/transport fixtures: post-cooldown turns produce one total provider attempt and one error notice; repeated finalization during pause performs zero model requests and returns the missing-contact blocker. Other regressions cover explicit retry, enforced cooldown, original-photo capture during pause, blocked sketches, pending-contact handling and transcript-preserving packet downloads. JavaScript checks verify repeated failures yield one notice per category and paused-state labeling.

The documented uvicorn startup and 21 actual local-server runtime checks pass with the available environment. Python compilation, browser JavaScript syntax, dependency consistency and Git whitespace checks pass. See audit_evidence/recovery-*.txt for logs, tests/test_failure_recovery.py for regressions, and CURRENT_AUDIT.md for the earlier audit.

## Limits and risks

NOT VERIFIED: actual Gemini speech, language switching, transcription accuracy, photo interpretation, and quota recovery with the user's credentials; real browser/device execution remains blocked/unavailable here. No Gemini key is configured in this worktree. These changes cannot increase an account's provider quota or prove why the user's provider returned an error without the sanitized status logs. Previously supplied transcript text is not automatically fabricated into normalized fields; after provider recovery, Retry claim update processes the latest retained conversation.

STILL FAILING: no executed checks. BLOCKED BY GEMINI/API QUOTA: no real quota response was observed here; controlled 429 fixtures verify handling only. Natural live speech is not deterministically filtered, so unsupported model assurances remain a live acceptance risk despite stronger backend contracts/prompts.

Conversation.txt deliberately contains all accepted claimant/agent text. Treat downloaded packets as private. Paused sessions now require an explicit user retry, including when a transient failure has recovered; this intentionally prevents background retry loops. State remains memory-only and is lost on reset/restart/expiry. Download before resetting. Retrying only a photo leaves claim processing paused until Retry claim update succeeds.

## Apply to your existing Windows app

1. Download and extract the updated app package. Stop the running uvicorn process first.
2. Back up your app folder. Copy the included insurance_claim_live_agent_team contents into your existing app folder. Preserve your own .env and virtual environment; neither is included in the package.
3. Restart with the README command and hard-refresh the browser. Your already-running local app was not modified remotely.
4. Use fictional data to reproduce the conversation. During a provider failure, new statements should remain in the transcript, one notice should appear, the notebook should say updates paused, and finishing should remain a draft without repeated Gemini calls.
5. After actual provider access returns, select Retry claim update once. Verify the latest date/contact/location in the notebook and downloaded facts. With incomplete policy/location/evidence, finalization must still refuse. Verify original photos and conversation.txt in draft downloads.
6. Test ambiguous phone readings, language preference, voice interruptions and camera start/stop with your real devices. Verify the agent does not say complete/securely saved or promise a later notification for a draft. If it does, keep the exact utterance and sanitized incident/status logs for further live diagnosis.
