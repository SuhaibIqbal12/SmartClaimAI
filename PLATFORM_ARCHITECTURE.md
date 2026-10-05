# Platform architecture

Browser messages and Live WebSocket events enter the existing FastAPI server. Typed transcripts are checkpointed before AI work. ADK/Gemini produces structured facts; Pydantic and deterministic rules validate them. Product mode binds identity to the selected policy, applies confirmed form corrections, recomputes the workflow and writes through ClaimService. The UI checklist and packet derive from that canonical workflow. AI receives no SQL connection or credentials.

## Schema

| Table | Purpose / integrity |
|---|---|
| claimants | Customer identity, unique email, timestamps |
| accounts | Salted password hash, fixed claimant/admin role, unique optional claimant FK |
| login_sessions | Hashed random token, account FK, indexed expiration |
| policies | Claimant FK, unique normalized policy number, dates, explicit terms |
| claims | Claimant/policy FKs, composite matching-owner FK, unique claimant/request key, incident columns, workflow JSON, optimistic version |
| conversation_turns | Claim FK, unique claim/turn ID, ordered text and timestamps |
| evidence | Claim FK, unique request key, private path, hash, size/type, analysis metadata/status |

Workflow JSON contains workflow-specific state; identity/policies/conversations/images have separate records. Initial Alembic migration is independent of current ORM metadata. Later schema changes require another migration.

## Persistence and provenance

Claim creation is idempotent. Repeated request keys return the same claim; keys reused for a different policy are rejected. Checkpoints use `UPDATE ... WHERE version = expected_version`, so stale writes fail with 409. Workflow, new transcript turns and evidence metadata commit in one transaction. Duplicate turns/uploads have database constraints.

Review-form corrections persist and override model suggestions. Confirm newer spoken corrections in the review form. Source IDs supplied by a model are not proof of correct interpretation: model-only facts remain unconfirmed; assumptions remain AI inferences. Identity is system_verified against the account's bound policy. AI cannot move a claim to another policy/owner. A model-suggested contact change loses its verified-profile label.

Original image bytes are validated and written with random names, private permissions and fsync before analysis. Downloads/hydration check SHA-256. Storage is never mounted publicly. User file names are never used as paths. A failed transaction removes newly created files; a crash between file write and DB commit can leave unreferenced private files. Reconcile against DB references and backups before deleting anything. Generated sketches are illustrations, never original evidence.

Statuses are draft, routing states, ready_for_review and packet_finalized. Finalization requires current validated facts plus existing document/safety/policy gates. No status means insurer submission. Evidence authenticity remains needs_review: AI analysis cannot certify it.

## APIs

| Endpoint | Permission / purpose |
|---|---|
| POST /api/auth/login, /logout; GET /me | Provisioned account, token cookies |
| GET/POST /api/claimants | Own profile/admin list; admin-only creation |
| GET /api/policies; /lookup?number= | Own policies/admin directory |
| POST /api/policies | Admin provisioning |
| GET/POST /api/claims | Owned history/idempotent claimant creation |
| GET/PATCH /api/claims/{id} | Owner/admin read; claimant correction with version |
| POST /api/claims/{id}/finalize | Claimant, gated packet finalization |
| GET /api/claims/{id}/packet | Owner/admin download |
| GET/POST /api/claims/{id}/evidence | Owner/admin list; claimant validated original upload |
| GET /api/evidence/{id}/file | Owner/admin integrity-checked bytes |
| Existing /api/sessions, /api/messages, /ws/live | Product mode requires token and existing owned claim; prototype retained without DB config |
| GET /api/ready | DB/schema readiness, sanitized errors |

Lists are limited to the latest 200 records; pagination/search at scale remain follow-up work. No vendor role or public self-registration exists. Admin provisioning/review does not grant claimant-edit or impersonation privileges.

## Security and limits

Provider errors pause expensive automatic work; rehydration restores that pause. Explicit retries respect cooldown. Model-independent review and originals remain usable. DB failures return 503 without SQL, parameters, credentials or success acknowledgement. Validation responses omit submitted inputs. Cookies are HttpOnly/SameSite Strict and Secure on HTTPS. Mutations require allowed Origin. WebSockets validate origin/ownership and recheck identity during input.

Local host/client restrictions remain. Passwords use PBKDF2-SHA256, 600,000 rounds and random salt. Random login tokens are hashed in DB, expire after eight hours and are revoked on logout/new sign-in. Login throttling is process-local. Password reset/MFA, centralized throttling, access audit logs, retention and consent require release-hardening work.

Use one server worker for local validation: live task coordination is process-local. Optimistic checks protect persisted writes; multi-worker live coordination is still needed. DB checkpoints use bounded synchronous PyMySQL I/O inside media handling, so load testing and async/worker isolation are required before high traffic. Original-image downloads load bytes into memory, with per-file/claim limits.
