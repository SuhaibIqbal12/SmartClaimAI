# SmartClaimAI

**AI-assisted insurance intake · FastAPI · Google ADK / Gemini · MySQL**

SmartClaimAI collects incident facts through voice, text, camera captures and file uploads, tracks missing information, and prepares a packet for human review. It does not decide coverage or submit claims to an insurer.

## Current implementation

- Authenticated claimant portal and read-only operations review, with administrator customer/policy provisioning.
- MySQL schema and Alembic migrations for claimants, policies, claims, conversation turns, evidence, accounts and login sessions.
- DB-backed policy lookup scoped to the signed-in claimant, idempotent claim creation, transaction checkpoints and optimistic version checks.
- Validated AI extraction, explicit correction form, conservative fact provenance and canonical server-side progress.
- Private original-image storage with integrity hashes; originals are saved before analysis. AI analysis never certifies authenticity.
- Existing voice, camera, AudioWorklet, avatar, transcript deduplication and provider-failure recovery paths retained.

**Verification limits:** relational/API behavior is tested with isolated SQLite fixtures and actual MySQL 8.4 in GitHub CI. Local MySQL socket creation remains blocked. Browser execution and physical media devices are not verified. No Gemini key is available here. See [PRODUCT_AUDIT.md](PRODUCT_AUDIT.md) for exact results and remaining acceptance checks. This is a product foundation awaiting those checks, not a verified production release.

## Choose a mode

| Mode | Configuration | Storage | Entry page |
|---|---|---|---|
| Local prototype | No `SMARTCLAIM_DATABASE_URL` | Memory only; expires/restart loses data | Existing conversation interface |
| Product | Migrated `mysql+pymysql` URL | MySQL + private evidence directory | Sign-in / claims dashboard |

The local prototype remains available for regression checks. Product mode never silently falls back to memory if MySQL fails.

## Setup

See [PRODUCT_SETUP.md](PRODUCT_SETUP.md) for complete Windows/VS Code commands, MySQL setup, migrations, administrator creation and development claimant provisioning. Keep your existing Gemini `.env` unchanged.

```bash
python -m venv .venv
# Windows: .\.venv\Scripts\Activate.ps1
# macOS/Linux: source .venv/bin/activate
python -m pip install -r requirements-dev.txt
# Set SMARTCLAIM_DATABASE_URL securely in the terminal, then:
python -m alembic upgrade head
python -m claim_platform.manage create-admin
python -m claim_platform.manage seed-demo
python -m uvicorn live_demo.server:app --host 127.0.0.1 --port 4177
```

Open [localhost:4177](http://127.0.0.1:4177/). Without the database variable the same server starts the memory-only prototype. Product sign-in credentials are created interactively; there are no built-in passwords. Do not seed fictional customers into a real customer database.

## Architecture

Browser → authenticated FastAPI routes → claim service → structured ADK/Gemini extraction → Pydantic and deterministic rules → relational transaction → canonical state / checklist / packet.

`claim_platform/` owns identity, policy lookup, persistence, corrections and evidence. `agent.py`, `schemas.py` and `policies.py` retain the existing claim workflow. `live_demo/server.py` adapts both HTTP and Live WebSocket events to durable checkpoints. The AI receives no SQL credentials or database execution tool.

See [PLATFORM_ARCHITECTURE.md](PLATFORM_ARCHITECTURE.md) for schema, endpoints, failure behavior and security boundaries, and [DEPLOYMENT_PREPARATION.md](DEPLOYMENT_PREPARATION.md) for the release gates. Nothing was deployed.

## Testing

```bash
python -m unittest discover -s tests -p 'test_*.py'
npm ci --ignore-scripts
npm test
# Set SMARTCLAIM_TEST_PYTHON to your venv Python executable if necessary:
npm run test:portal-integration
```

The portal integration tests emulate the DOM and call real FastAPI routes with TestClient. They do not prove physical-browser/device compatibility. For MySQL tests, create a dedicated `smartclaim_test` database and set `SMARTCLAIM_TEST_DATABASE_URL`; see setup instructions. Never point tests at production.

Historical reliability reports remain in `AUDIT.md`, `CURRENT_AUDIT.md`, `FAILURE_RECOVERY.md` and `CUSTOMER_RELIABILITY_AUDIT.md`. Their counts describe earlier versions; the current results are in `PRODUCT_AUDIT.md`: 217 local checks and 243 checks in MySQL CI passed, with zero failures/errors/skips.

## Optional live avatar

Requires Google Cloud access to Gemini Live and Application Default Credentials. The Python requirements include avatar support.

```bash
gcloud auth application-default login
```

Add to `.env`, then restart the server:

```dotenv
FNOL_AVATAR_NAME=Kira
FNOL_AVATAR_PROJECT=your-project-id
FNOL_AVATAR_LOCATION=us-central1
FNOL_AVATAR_VOICE=Kore
```

* Keep `GOOGLE_API_KEY` and `GOOGLE_GENAI_USE_VERTEXAI=False` for claim processing and sketches.
* Only the avatar connection uses the Cloud project and credentials above.
* Leave both `FNOL_AVATAR_NAME` and `FNOL_AVATAR_IMAGE` unset for voice-only mode.
* Playback requires Media Source Extensions and H.264/AAC support. Unsupported browsers use voice mode.
* If autoplay is blocked, select **Play voice and video**. Decoder failures offer **Continue with voice**.
* Avatar video is separate from the claimant's camera and never counts as evidence.

### Custom appearance

Custom portraits require a Google Cloud project allowlisted for custom avatars.

```dotenv
FNOL_AVATAR_IMAGE=/path/to/your/avatar.png
FNOL_AVATAR_VOICE=Kore
```

* Supply a PNG under 5 MB, at least 704 × 1280 pixels.
* Paths can be absolute or relative to the app directory.
* The image overrides `FNOL_AVATAR_NAME` as the API's avatar reference.
* Stock-avatar clothing cannot be changed through a prompt.

## Configuration

Restart the server after changing `.env`.

| Variable | Default | Purpose |
| --- | --- | --- |
| `FNOL_GEMINI_LIVE_MODEL` | `gemini-3.8-live` | Live conversation and avatar |
| `FNOL_SKETCH_MODEL` | `gemini-3.1-flash-image` | Incident sketches |
| `FNOL_VOICE` | `Kore` | Voice-only responses |
| `FNOL_TRANSCRIPTION_VOCABULARY` | Empty | Comma-separated speech-recognition hints |
| `FNOL_AVATAR_NAME` | Empty | Prebuilt avatar; empty disables it unless an image is set |
| `FNOL_AVATAR_PROJECT` | Empty | Avatar Cloud project |
| `FNOL_AVATAR_LOCATION` | `us-central1` | Avatar API region |
| `FNOL_AVATAR_VOICE` | `Kore` | Avatar voice |
| `FNOL_AVATAR_IMAGE` | Empty | Custom portrait path |

Vocabulary hints are optional, do not establish identity, and do not guarantee spelling. The template includes no personal name overrides or fixed conversation script.

## Camera and sketch behavior

| Input | Behavior |
| --- | --- |
| Camera off, with enough incident detail | Draw an illustration |
| Camera on, showing damage | Capture and independently verify the frame |
| Unclear camera view | Ask for a clearer view |
| Explicit diagram request | Draw in either camera mode |
| Correction to a sketch | Redraw using the corrected details |

* Greetings, vague descriptions, and no-loss inspections do not trigger automatic sketches.
* Generated sketches are illustrations, not photographic evidence.
* Documents described as available are not marked received until captured by the server.

## Try a claim

Use this fictional example with the camera off:

> I'm Maya Singh, policy H0-44721. Our basement flooded when the sump pump failed.
>
> Nobody is hurt. Water entered by the stairs and spread across the carpet toward the boxes.

The agent checks the mock policy, records the facts, asks for missing details, and sketches when it has enough scene information.

### Mock policies

| Policy | Policyholder | Type | Status |
| --- | --- | --- | --- |
| H0-44721 | Maya Singh | Homeowners | Active |
| AUTO-90210 | Jordan Lee | Auto | Active |
| RNT-3008 | Priya Shah | Renters | Active |
| TRV-7711 | Alex Chen | Travel | Active |
| MED-5520 | Sam Rivera | Medical reimbursement | Active |
| AUTO-11111 | Chris Park | Auto | Lapsed |

Unknown, lapsed, mismatched, and out-of-period policies route to human review. These records are examples, not a carrier connection.

## Architecture

| Component | Responsibility |
| --- | --- |
| `agent.py` | ADK graph: normalization, classification, validation, and packet generation |
| `policies.py`, `schemas.py` | Intake rules, routing, and structured data |
| `policy_directory.py` | Mock policy records |
| `live_demo/live_tools.py` | Live configuration, prompts, and tool declarations |
| `live_demo/server.py` | Sessions, WebSocket transport, tools, and downloads |
| `live_demo/app.js` | Conversation, camera input, and notebook updates |
| `live_demo/avatar.js` | Synchronized avatar playback, interruption, and fallback |
| `live_demo/index.html`, `styles.css` | Responsive interface |

* `gemini-3.8-live` handles conversation, camera input, and optional avatar output.
* `gemini-3.8-flash` extracts claim facts and verifies captured photos.
* `gemini-3.1-flash-image` generates sketches.
* Background tools: `lookup_policy`, `sync_claim_packet`, `pin_evidence_photo`, and `draw_incident_sketch`.
* Tools run without blocking conversation. Urgent results can interrupt; other results arrive when idle.
* The claim graph also runs after finalized claimant turns and caches results by claim revision.


## License and attribution

Built on the insurance claim live-agent example from Shubham Saboo's awesome-llm-apps project. The Apache-2.0 license and required upstream notices are preserved in `LICENSE` and `NOTICE`. SmartClaimAI-specific reliability, persistence, portal and test changes are additions to that base.
