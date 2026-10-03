"""Product APIs mounted on the existing FastAPI app."""
import base64
import hashlib
import time
from collections import deque
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.exceptions import RequestValidationError
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy import text

from .contracts import Credentials, CustomerCreate, PolicyCreate, ClaimCreate, ClaimPatch, EvidenceUpload, UserView, CustomerView, PolicyView, ClaimView


def install(server):
    router = APIRouter()
    attempts = {}
    ip_attempts = {}

    def service():
        if server.platform is None:
            raise HTTPException(503, "Product mode is not configured. Follow PRODUCT_SETUP.md")
        return server.platform

    def user(request):
        return service().authenticate(request.cookies.get("smartclaim_auth"))

    def session(request, claim_id):
        current = user(request)
        if current["role"] != "claimant":
            raise HTTPException(403, "Administrator claim review is read-only")
        return server.owned_session(claim_id, request.cookies.get("smartclaim_auth"))

    @server.app.exception_handler(SQLAlchemyError)
    async def database_error(request, exc):
        # Driver exceptions can contain a URL, SQL parameters or claimant data.
        server.logger.error("database_operation_failed exception_type=%s", type(exc).__name__)
        return JSONResponse(status_code=503, content={"detail": "Storage is unavailable. Your latest change was not confirmed saved. Please retry later."})

    @server.app.exception_handler(RequestValidationError)
    async def validation_error(request, exc):
        return JSONResponse(status_code=422, content={"detail": "Please check the fields you entered", "fields": [".".join(map(str, e["loc"][1:])) for e in exc.errors()]})

    @router.post("/api/auth/login", response_model=UserView)
    def login(data: Credentials, request: Request, response: Response):
        key = hashlib.sha256((request.client.host + data.email).encode()).hexdigest()
        stamp = time.monotonic()
        if len(attempts) > 1000:
            attempts.clear()
        recent = attempts.setdefault(key, deque(maxlen=5))
        while recent and stamp - recent[0] > 60:
            recent.popleft()
        if len(recent) >= 5:
            raise HTTPException(429, "Too many sign-in attempts. Wait one minute")
        recent.append(stamp)
        ip_key = hashlib.sha256(request.client.host.encode()).hexdigest()
        if len(ip_attempts) > 1000:
            ip_attempts.clear()
        ip_recent = ip_attempts.setdefault(ip_key, deque(maxlen=30))
        while ip_recent and stamp - ip_recent[0] > 60:
            ip_recent.popleft()
        if len(ip_recent) >= 30:
            raise HTTPException(429, "Too many sign-in attempts. Wait one minute")
        ip_recent.append(stamp)
        token = service().login(data)
        recent.clear()
        ip_recent.pop()
        for name in ("smartclaim_auth", "intake_owner"):
            response.set_cookie(name, token, httponly=True, samesite="strict", secure=request.url.scheme == "https", max_age=28800)
        return service().authenticate(token)

    @router.post("/api/auth/logout")
    async def logout(request: Request, response: Response):
        current = user(request)
        service().logout(request.cookies.get("smartclaim_auth"))
        for intake in list(server.sessions.values()):
            if intake.owner == current["id"]:
                await server.discard_session(intake)
        response.delete_cookie("smartclaim_auth")
        response.delete_cookie("intake_owner")
        return {"signed_out": True}

    @router.get("/api/auth/me", response_model=UserView)
    def me(request: Request):
        return user(request)

    @router.get("/api/ready")
    def readiness():
        if server.platform is None:
            return {"ready": True, "mode": "prototype", "durable_storage": False}
        with service().db.engine.connect() as connection:
            revision = connection.scalar(text("SELECT version_num FROM alembic_version"))
            if revision != "0001":
                raise HTTPException(503, "Database migration is required before product use")
        return {"ready": True, "mode": "product", "durable_storage": True, "schema": revision}

    @router.get("/api/claimants", response_model=list[CustomerView])
    def customers(request: Request):
        return service().customers(user(request))

    @router.post("/api/claimants", status_code=201, response_model=CustomerView)
    def add_customer(data: CustomerCreate, request: Request):
        service().admin(user(request))
        return service().add_customer(data)

    @router.get("/api/policies", response_model=list[PolicyView])
    def policies(request: Request):
        return service().policies(user(request))

    @router.get("/api/policies/lookup", response_model=PolicyView)
    def lookup(request: Request, number: str):
        if len(number) > 80:
            raise HTTPException(422, "Policy number is too long")
        result = service().policy_lookup(user(request), number)
        if not result["found"]:
            raise HTTPException(404, result["message"])
        return result

    @router.post("/api/policies", status_code=201)
    def add_policy(data: PolicyCreate, request: Request):
        service().admin(user(request))
        return {"id": service().add_policy(data)}

    @router.post("/api/claims", status_code=201, response_model=ClaimView, response_model_exclude_none=True)
    def create_claim(data: ClaimCreate, request: Request):
        claim_id = service().create_claim(user(request), data)
        return service().claim(user(request), claim_id)

    @router.get("/api/claims", response_model=list[ClaimView], response_model_exclude_none=True)
    def claims(request: Request):
        return service().claims(user(request))

    @router.get("/api/claims/{claim_id}", response_model=ClaimView, response_model_exclude_none=True)
    def claim(claim_id: str, request: Request):
        current = user(request)
        result = service().claim(current, claim_id)
        intake = service().hydrate(current, claim_id, server.IntakeSession)
        result["state"] = server._current_ui_state(intake)
        result["evidence"] = service().evidence(current, claim_id)
        return result

    @router.patch("/api/claims/{claim_id}", response_model=ClaimView, response_model_exclude_none=True)
    async def correct(claim_id: str, data: ClaimPatch, request: Request):
        intake = session(request, claim_id)
        async with intake.workflow_lock:
            service().apply_corrections(intake, data)
        return {**service().claim(user(request), claim_id), "state": server._current_ui_state(intake)}

    @router.post("/api/claims/{claim_id}/finalize")
    async def finalize(claim_id: str, request: Request):
        intake = session(request, claim_id)
        async with intake.workflow_lock:
            result = server.finalize_packet(intake)
            service().checkpoint(intake)
        return result

    @router.get("/api/claims/{claim_id}/packet")
    def packet(claim_id: str, request: Request):
        intake = service().hydrate(user(request), claim_id, server.IntakeSession)
        return server.packet_response(intake)

    @router.get("/api/claims/{claim_id}/evidence")
    def evidence(claim_id: str, request: Request):
        return service().evidence(user(request), claim_id)

    @router.post("/api/claims/{claim_id}/evidence", status_code=201)
    async def upload(claim_id: str, data: EvidenceUpload, request: Request):
        intake = session(request, claim_id)
        try:
            raw = data.decode()
        except ValueError:
            raise HTTPException(422, "The image could not be read") from None
        mime = service().validate_image(raw)
        async with intake.workflow_lock:
            existing = next((p for p in intake.evidence_photos if p.get("frame_id") == data.idempotency_key), None)
            if existing:
                return {"id": existing["id"], "state": server._current_ui_state(intake)}
            if len(intake.evidence_photos) >= server.MAX_PHOTOS:
                raise HTTPException(422, "Evidence limit reached")
            photo = {"id": server.uuid.uuid4().hex, "frame_id": data.idempotency_key,
                     "data_url": server._data_url(raw, mime), "caption": "Original uploaded; analysis pending",
                     "claimant_description": data.description, "confirmed": False, "visual_support": False,
                     "evidence_type": "uploaded image", "source_kind": "uploaded_evidence", "analysis_status": "pending",
                     "authenticity_status": "uncertain", "document_types": [], "captured_at": server.datetime.now().astimezone().isoformat()}
            intake.evidence_photos.append(photo)
            intake.revision += 1
            try:
                service().checkpoint(intake)
            except BaseException:
                intake.evidence_photos.remove(photo)
                intake.revision -= 1
                raise
        return {"id": photo["id"], "state": server._current_ui_state(intake), "message": "Original saved. Analysis is pending; use Analyze when available"}

    @router.get("/api/evidence/{evidence_id}/file")
    def evidence_file(evidence_id: str, request: Request):
        data, mime = service().evidence_file(user(request), evidence_id)
        return Response(data, media_type=mime, headers={"X-Content-Type-Options": "nosniff", "Content-Disposition": 'inline; filename="evidence-image"'})

    @router.get("/intake")
    def intake_page():
        return FileResponse(server.DEMO_DIR / "index.html")

    @router.get("/portal.js")
    def portal_js():
        return FileResponse(server.DEMO_DIR / "portal.js", media_type="text/javascript")

    @router.get("/portal.css")
    def portal_css():
        return FileResponse(server.DEMO_DIR / "portal.css", media_type="text/css")

    server.app.include_router(router)
