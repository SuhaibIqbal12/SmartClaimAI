# SmartClaimAI

**AI-assisted insurance claim intake with durable claim review.**

SmartClaimAI helps a claimant record an incident through conversation, review the captured facts, attach original evidence and prepare a claim packet for human review. Its deterministic workflow tracks missing information and keeps confirmed corrections authoritative.

> AI assists with intake. SmartClaimAI does not decide coverage, approve a claim or submit it to an insurer.

## What it does

- Provides authenticated claimant and administrator portals.
- Stores claimant-owned policies, claims, conversation turns and evidence in MySQL.
- Supports voice and text intake, plus camera or file evidence in the existing live interface.
- Validates extracted facts and tracks their sources, review corrections and outstanding checklist items.
- Saves validated original images before AI analysis and records hashes for integrity checks.
- Preserves claim state across refreshes and server restarts; rejects stale updates.
- Produces a review packet whose status does not imply insurer submission.
- Handles provider failures without treating an unsuccessful update as a confirmed save.

## Project status

The automated suites pass locally and in MySQL-backed GitHub Actions. Gemini live access, physical camera/microphone behavior and real-browser acceptance still need testing on a configured machine. This repository is a tested product foundation, not a claim of production certification.

| Verification | Result |
|---|---:|
| Local automated checks | 235 passed |
| MySQL CI automated checks | 274 passed |
| Failed, errored or skipped in final runs | 0 |

[View the latest successful GitHub Actions run](https://github.com/SuhaibIqbal12/SmartClaimAI/actions/runs/37231125472) · [Read the audit and remaining acceptance steps](LEFTOVER_WORK.md)

## Technology and engineering skills

| Area | Technologies and patterns used |
|---|---|
| Backend APIs | Python, FastAPI, HTTP and WebSocket endpoints |
| AI integration | Google ADK and Gemini, structured outputs, provider-failure handling |
| Data validation | Pydantic schemas, deterministic claim rules and canonical state |
| Persistence | MySQL 8, SQLAlchemy, Alembic migrations, transaction checkpoints |
| Identity and access | Password hashing, role-based access, ownership checks, signed-in sessions, shared rate limits |
| Evidence handling | Image validation, private file storage, SHA-256 integrity hashes |
| Frontend | HTML, CSS, JavaScript, browser media APIs |
| Testing and automation | Python `unittest`, Node.js tests, jsdom API integration, GitHub Actions with MySQL service |
| Reliability patterns | Idempotency, optimistic version checks, durable recovery, sanitized errors |

## Architecture

```mermaid
flowchart LR
    Browser[Claimant or administrator portal] --> API[FastAPI HTTP and WebSocket]
    API --> Service[Claim service and access checks]
    Service --> AI[Structured AI extraction]
    Service --> Rules[Validation and deterministic workflow]
    Rules --> Store[(MySQL claim state)]
    Service --> Evidence[(Private original evidence)]
    Store --> Review[Checklist and review packet]
    Evidence --> Review
```

The model does not receive SQL credentials or direct database access. The service validates and persists accepted changes; checklist progress and packet readiness come from canonical claim state, not an AI success message. Camera images are stored as originals before their separate analysis step.

## Run locally

Use the complete [Windows/VS Code setup guide](PRODUCT_SETUP.md). Product mode requires Python 3.12+, MySQL 8+ and database migration `0002`.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
# Set SMARTCLAIM_DATABASE_URL securely in this terminal; setup guide has steps.
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m claim_platform.manage create-admin
.\.venv\Scripts\python.exe -m uvicorn live_demo.server:app --host 127.0.0.1 --port 4177
```

Open [http://127.0.0.1:4177](http://127.0.0.1:4177) and check `/api/ready` reports `product` mode with schema `0002`. Without a database URL, the server starts the earlier memory-only prototype; prototype data is not durable. Keep `.env` and database credentials private. Never seed fictional accounts into a real customer database.

## Test

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p 'test_*.py'
npm ci --ignore-scripts
npm test
$env:SMARTCLAIM_TEST_PYTHON = (Resolve-Path .\.venv\Scripts\python.exe).Path
npm run test:portal-integration
```

The local suites use isolated fixtures and mock provider responses. CI also runs the platform tests against a disposable MySQL 8 service. DOM integration calls the real FastAPI routes but does not replace real-browser or device testing. For database setup and manual acceptance, see [PRODUCT_SETUP.md](PRODUCT_SETUP.md).

## Repository map

| Path | Purpose |
|---|---|
| `claim_platform/` | Account, policy, claim, evidence and persistence services |
| `migrations/` | Versioned Alembic schema migrations |
| `live_demo/` | Existing conversation UI, server, and claimant/admin portal |
| `tests/` | Workflow, security, persistence, client and portal regression suites |
| `.github/workflows/` | Automated Python, client and MySQL CI |
| `PRODUCT_SETUP.md` | Local setup and step-by-step acceptance |
| `PLATFORM_ARCHITECTURE.md` | Product data model and application design |
| `PRODUCT_AUDIT.md` | Engineering audit and verified findings |
| `LEFTOVER_WORK.md` | Latest test counts, remaining gaps and manual test plan |
| `DEPLOYMENT_PREPARATION.md` | Outstanding production requirements |

## Safety and release limits

- Claim packets are for review; they are not insurer submissions or coverage decisions.
- Image analysis does not certify authenticity.
- Live Gemini requires a locally configured provider key and available quota. Do not put keys in client code, README examples or Git commits.
- Test with fictional claimants. Complete browser, microphone, camera, privacy, backup, MFA and operational security reviews before any production use.
- Preserve the upstream Apache-2.0 license and notices in `LICENSE` and `NOTICE`.

## License and attribution

This project adapts the insurance claim live-agent example from [Shubham Saboo's awesome-llm-apps repository](https://github.com/Shubhamsaboo/awesome-llm-apps). Upstream license and attribution notices are preserved. SmartClaimAI-specific persistence, access controls, portals and tests extend that example.
