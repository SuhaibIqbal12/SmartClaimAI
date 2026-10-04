# Product setup in VS Code

Use your existing SmartClaimAI folder, containing `requirements.txt`. Keep your existing Gemini `.env` unchanged. Product mode requires MySQL 8+, Python 3.12 and a migrated database. Node 20+ is needed only for client tests.

## Windows PowerShell

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
```

If activation is restricted, use `.\.venv\Scripts\python.exe` instead of `python`; you do not need to change the machine execution policy.

## MySQL

Install/start MySQL Community Server locally. In MySQL Workbench, create a `smartclaim` database with InnoDB/utf8mb4 and a dedicated `smartclaim` application account. Grant rights only to that database. Do not use root for the app. A separate migration account is recommended for production.

Alternatively, with Docker Desktop, set temporary passwords and start the optional local DB. No default passwords are supplied:

```powershell
$env:MYSQL_ROOT_PASSWORD = [System.Net.NetworkCredential]::new('', (Read-Host 'Local MySQL root password' -AsSecureString)).Password
$env:MYSQL_PASSWORD = [System.Net.NetworkCredential]::new('', (Read-Host 'Application DB password' -AsSecureString)).Password
docker compose -f compose.mysql.yaml up -d
```

This creates a local database only, not a SmartClaimAI deployment. Never commit credentials or database volumes.

Set the URL securely in the same VS Code terminal, then migrate and provision:

```powershell
$dbPassword = [System.Net.NetworkCredential]::new('', (Read-Host 'Application DB password' -AsSecureString)).Password
$env:SMARTCLAIM_DATABASE_URL = 'mysql+pymysql://smartclaim:' + [uri]::EscapeDataString($dbPassword) + '@127.0.0.1:3306/smartclaim?charset=utf8mb4'
Remove-Variable dbPassword
$env:SMARTCLAIM_EVIDENCE_DIR = Join-Path $PWD 'private-evidence'
python -m alembic upgrade head
python -m claim_platform.manage create-admin
```

Administrator creation prompts for email/password (at least 12 characters), creates the initial administrator once, and has no default credentials. Keep this terminal open; its environment variables do not automatically carry to a new terminal. On macOS/Linux, activate with `source .venv/bin/activate`, export the same variables through your secret manager/password prompt, and run the same Python commands. URL-encode special characters in credentials.

For fictional development records on an empty development DB only:

```powershell
python -m claim_platform.manage seed-demo
```

This prompts for a development claimant password and creates Maya (`maya@example.test`, H0-44721), Rahul (`rahul@example.test`, H0-44722) and Aisha (`aisha@example.test`, H0-44723). It is a one-time explicit seed, not an automatic startup operation. Duplicate records are rejected. Complete a partial seed through admin provisioning rather than rerunning blindly.

## Start

```powershell
python -m uvicorn live_demo.server:app --host 127.0.0.1 --port 4177
```

Open http://127.0.0.1:4177. Sign in as admin to add customers/policies; sign in as a claimant to start a draft. Manual fact review, originals and packet downloads do not need Gemini. AI extraction, voice, sketches and image analysis need your existing Gemini configuration and available quota. Never enter an API key into the UI.

Without `SMARTCLAIM_DATABASE_URL`, the same command opens the earlier memory-only prototype. Product mode never silently falls back to memory if MySQL fails. Check `/api/ready` before persistence acceptance.

## Tests

Normal tests use isolated SQLite fixtures, controlled AI responses and no real Gemini calls:

```powershell
python -m unittest discover -s tests -p 'test_*.py'
npm ci --ignore-scripts
npm test
$env:SMARTCLAIM_TEST_PYTHON = (Resolve-Path .\.venv\Scripts\python.exe).Path
npm run test:portal-integration
```

For actual MySQL integration, create a separate disposable `smartclaim_test` database and grant a test account rights to it. Set `SMARTCLAIM_TEST_DATABASE_URL` securely to that URL using the same prompt pattern, then run the Python suite. The suite refuses database names not starting with `smartclaim_test`, applies migrations and creates fictional fixtures. Never point it at a customer database. It runs a second copy of the platform tests against MySQL. That run has NOT BEEN VERIFIED in the implementation environment.

## Manual acceptance

1. Sign in as Maya, verify H0-44721/profile and create one draft. Reopen from history.
2. Save incident date/time/location/description/damage/safety in the review form. Refresh, stop/restart backend and reopen; verify every field and progress persists.
3. Upload JPEG/PNG. Download the original and compare bytes/hash. Restart before analysis; original must remain. Retry analysis once if quota permits.
4. Supply conflicting AI details. Bound policy identity must stay unchanged; confirmed review-form corrections take precedence. Confirm a newer correction in that form.
5. Deny then allow microphone/camera permission. Start/stop, navigate away, reconnect. Recording indicators must stop. Confirm no duplicate voice or transcript events.
6. Supply actual required documents. Check missing items before finalizing. Download packet and verify originals, transcript, facts and draft/finalized label. No insurer submission should be claimed.
7. Sign in as Rahul. Maya's policy, claim, packet, evidence and WebSocket must be unavailable. Admin review should work without claimant-edit privileges.
8. Quota failure should produce one plain notice, preserve transcript/original and avoid extraction-success claims. Refresh must not restart automatic provider calls. Restore quota and retry explicitly.

Real MySQL, physical media, real Gemini and browser acceptance remain required before release. See PRODUCT_AUDIT.md.


## Account-security update (2026-10-04)

Stop the server and back up your local MySQL database before upgrading. In the same VS Code terminal where you configured `SMARTCLAIM_DATABASE_URL`, run:

```powershell
python -m alembic upgrade head
python -m uvicorn live_demo.server:app --host 127.0.0.1 --port 4177
```

The expected schema revision is now **0002**. The migration preserves existing accounts, password hashes, policies and claims; it adds nullable recovery fields and two security tables. No `.env` or Gemini-key changes are required. Do not run test suites against a customer database.

After sign-in, open **Change your password** in the dashboard. Enter the current password, the new password twice, and submit. Successful changes revoke all account sign-ins and close active intake sessions; stored claims remain available after signing in again. Incorrect current passwords keep the current sign-in active. Password spaces are significant now. If an old password was provisioned with surrounding spaces, the old version stored its trimmed form; sign in using that form or use operator-assisted recovery.

Recovery is intentionally operator-assisted. There is no email service or public recovery-code issuance endpoint. An operator with local database access must independently verify the established account owner, then run:

```powershell
python -m claim_platform.manage issue-reset
```

Enter the account email and type `VERIFIED` only after verifying ownership. Deliver the displayed code privately to that owner through an established trusted channel; do not put it in chat, source, URLs, screenshots or logs. The code expires after 15 minutes, works once, and a replacement code cancels the previous one. The owner opens **Recover your account** on the sign-in screen and enters the code and new password twice. Recovery revokes all sign-ins and requires a normal login. The application stores only the code hash. Notification delivery and MFA are still production release requirements.

Sign-in attempts use shared database counters: five attempts per account and thirty per client IP in a one-minute fixed window. A successful attempt releases its own reservation; earlier failures remain counted. Password changes and recovery have separate windows. Wait one minute after a limit response. Proxy headers do not override the direct client address. Run this local maintenance command periodically when the server is stopped to remove expired counter rows:

```powershell
python -m claim_platform.manage prune-auth-limits
```

Signed-in administrators can inspect the latest 200 redacted events at `/api/security/events`. Events cover authentication/recovery outcomes and product claim-detail/packet reads; they contain IDs, action, outcome and timestamp, not passwords, recovery codes, tokens, email addresses, dialogue or image bytes. This is a limited application audit, not a tamper-proof external audit trail or complete audit of every legacy route.

Manual account acceptance: confirm a wrong current password leaves the account signed in; change it and confirm the old sign-in/password stop working; privately issue a recovery code, reset, and confirm replay/expiry/replaced codes fail; confirm a claimant gets 403 on the events endpoint. Use fictional accounts for acceptance. See LEFTOVER_WORK.md for the latest verified counts and remaining blockers.
