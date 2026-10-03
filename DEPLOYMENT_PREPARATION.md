# Deployment preparation — nothing deployed

Do not expose this local-only server publicly. Automated tests alone do not prove production readiness.

Before release:

1. Pass actual MySQL integration, migrate a clean staging InnoDB/utf8mb4 DB, and verify backup/restore. Use separate least-privilege application/migration accounts, TLS and managed secrets.
2. Complete real Gemini/browser/device acceptance in PRODUCT_SETUP.md. Validate facts, evidence hashes, packet gates and restart recovery; never use real customer data in CI.
3. Add privacy/consent/retention/deletion policy, access audit logging, encrypted private storage, backups and recovery. AI analysis is not authenticity or coverage certification.
4. Add password change/reset, MFA for admins and centralized throttling; review the threat model and perform independent security testing.
5. Design trusted proxy, allowed host and origin rules before changing local-only guards. Use HTTPS/Secure cookies/CSP; keep evidence private and frontend/API on a controlled origin.
6. Load-test event-loop delays, DB failures, image-memory limits and concurrency. Move blocking I/O off the media loop and add distributed live-session coordination before multiple workers.
7. Monitor sanitized error IDs, provider quota/errors, DB readiness and task failures. Never log credentials, dialogue, image bytes or sensitive claimant facts.
8. Run all tests and complete NOT VERIFIED checks in PRODUCT_AUDIT.md, then obtain deployment authorization for the selected services.

No deployment, insurer submission, carrier integration, managed object store or compliance guarantee is included.
