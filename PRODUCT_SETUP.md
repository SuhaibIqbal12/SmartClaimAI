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

For actual MySQL integration, create a separate disposable `smartclaim_test` database and grant a test account rights to it. Set `SMARTCLAIM_TEST_DATABASE_URL` securely to that URL using the same prompt pattern, then run the Python suite. The suite refuses database names not starting with `smartclaim_test`, applies migrations and creates fictional fixtures. Never point it at a customer database. It runs a second copy of the platform tests against MySQL. GitHub CI has passed this suite against MySQL 8.4. Your local installation still needs its own acceptance run.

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
