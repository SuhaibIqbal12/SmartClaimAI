"""Isolated API bridge for DOM-emulated UI tests. Not a product launcher."""
import json
import sys
import tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fastapi.testclient import TestClient
from live_demo import server
from claim_platform.models import Base
from claim_platform.database import Database
from claim_platform.service import ClaimService
from claim_platform.contracts import CustomerCreate, PolicyCreate, Credentials

db = Database("sqlite://", testing=True)
Base.metadata.create_all(db.engine)
with tempfile.TemporaryDirectory() as directory:
    service = ClaimService(db, directory)
    service.add_admin(Credentials(email="admin@example.test", password="DOM-test-password-29"))
    customer = service.add_customer(CustomerCreate(name="Maya Singh", email="maya@example.test", password="DOM-test-password-29"))
    service.add_policy(PolicyCreate(claimant_id=customer["id"], policy_number="H0-44721", policy_type="Homeowners", effective_start="2026-01-01", effective_end="2026-12-31"))
    server.platform = service
    with TestClient(server.app, base_url="http://localhost:4177", headers={"Origin": "http://localhost:4177"}) as client:
        for line in sys.stdin:
            request = json.loads(line)
            response = client.request(request.get("method", "GET"), request["path"], content=request.get("body"), headers={"Content-Type": "application/json"})
            print(json.dumps({"id": request["id"], "status": response.status_code, "text": response.text}), flush=True)
    db.close()
