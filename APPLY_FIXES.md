# Apply and test these fixes on Windows

This package contains only the insurance claim app, its tests, and the audit. It does not modify your existing Windows directory automatically. Keep your original folder as a backup. No credentials, virtual environment, user intakes, or full 314 MB repository are included.

1. Extract this ZIP into a new folder, for example `D:\AI-Projects\SmartClaimAI-review`.
2. Open PowerShell in its `insurance_claim_live_agent_team` subfolder.
3. Create an isolated environment and install the app plus test dependencies:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
```

4. In this NEW review folder, create `.env` from `.env.example`, or copy your existing `.env` locally. Keep the API key private. Set `GOOGLE_GENAI_USE_VERTEXAI=False` and `GOOGLE_API_KEY`. Leave avatar settings empty for initial voice-only testing.
5. Start the app:

```powershell
.\.venv\Scripts\python.exe -m uvicorn live_demo.server:app --reload --host 127.0.0.1 --port 4177
```

6. Open `http://127.0.0.1:4177/`. Use localhost, not a LAN IP or the HTML file directly.
7. Run all tests in a second PowerShell window from the same folder. JavaScript tests require Node.js:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_*.py"
node tests/client-regressions.cjs
node tests/avatar-player.cjs
node tests/audio-worklet.cjs
```

## Acceptance check with your own credentials and devices

- Type: "My name is Maya Singh. My policy is H0-44721. Heavy rain flooded my house on October 1, 2026 at 10:40 a.m. Two feet of water damaged my sofa and furniture. I am safe now."
- The notebook should collect the supplied facts. Contact and an exact loss location remain missing. A house without an address or city is not a complete location. It must remain a draft.
- Supply a contact and exact location, then correct the date. Only the latest valid correction should appear.
- Try short replies to the preceding question: "No", "Living room", or "Yesterday". Semantic accuracy requires checking the actual model output; deterministic tests do not establish live-model understanding.
- Deny microphone permission and continue by typing. Then permit it, start/stop voice, and interrupt a response.
- Turn the camera on/off, show relevant damage, and inspect captured-photo labels. Original images should remain available if analysis fails. Use "Retry analysis" after the cooldown.
- If a provider usage limit is reached, do not repeatedly reconnect. Wait for the cooldown and try "Retry claim update". Some daily quotas require a reset, an eligible project, or billing; code cannot restore unavailable quota.
- Disconnect/reconnect and confirm the same intake is restored. Automatic reconnect restores the connection; you must tap Talk or Show camera again to reactivate devices.
- Ask to finish while information/evidence is missing. Backend finalization must refuse. You can still leave or download a draft.
- Download the packet and confirm the exact originals, evidence metadata, and separately labeled illustration are present.

All intake data remains in server memory. Restart, expiry, or New intake removes it. Download before leaving if you need a copy. No durable database, insurer submission, deployment, or production security design was added.

## GitHub

The patch was prepared on `fix/smartclaim-reliability`, based on upstream commit `4bf51ab`. The included patch applies from the root of an upstream Git checkout. For the downloaded ZIP project, use this replacement app folder instead. Do not delete your existing `.env` when copying files.

A GitHub profile is not a repository target. Publishing requires access to your account and the URL of an existing repository. This phase does not create the final repository.
