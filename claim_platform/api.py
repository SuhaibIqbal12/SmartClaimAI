"""Product APIs mounted on the existing FastAPI app."""
import base64
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.exceptions import RequestValidationError
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy import text

from .contracts import Credentials, PasswordChange, PasswordReset, CustomerCreate, PolicyCreate, ClaimCreate, ClaimPatch, EvidenceUpload, UserView, CustomerView, PolicyView, ClaimView


def install(server):
    router = APIRouter()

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
        keys = service().reserve_auth_attempt(request.client.host, data.email)
        token = service().login(data)
        service().release_auth_attempt(keys)
        for name in ("smartclaim_auth", "intake_owner"):
            response.set_cookie(name, token, httponly=True, samesite="strict", secure=request.url.scheme == "https", max_age=28800)
        return service().authenticate(token)

    async def close_account_sessions(account_id):
        for intake in list(server.sessions.values()):
            if intake.owner == account_id:
                await server.discard_session(intake)

    def clear_auth_cookies(response):
        response.delete_cookie("smartclaim_auth")
        response.delete_cookie("intake_owner")

    @router.post("/api/auth/password")
    async def change_password(data: PasswordChange, request: Request, response: Response):
        current = user(request)
        keys = await run_in_threadpool(service().reserve_auth_attempt, request.client.host, current["id"], "password_change")
        await run_in_threadpool(service().change_password, current, data)
        await run_in_threadpool(service().release_auth_attempt, keys)
        await close_account_sessions(current["id"])
        clear_auth_cookies(response)
        return {"password_changed": True, "sign_in_required": True}

    @router.post("/api/auth/reset")
    async def reset_password(data: PasswordReset, request: Request, response: Response):
        keys = await run_in_threadpool(service().reserve_auth_attempt, request.client.host, request.client.host, "password_reset")
        account_id = await run_in_threadpool(service().reset_password, data)
        await run_in_threadpool(service().release_auth_attempt, keys)
        await close_account_sessions(account_id)
        clear_auth_cookies(response)
        return {"password_changed": True, "sign_in_required": True}

    @router.get("/api/security/events")
    def security_events(request: Request):
        return service().security_events(user(request))

    @router.post("/api/auth/logout")
    async def logout(request: Request, response: Response):
        current = user(request)
        service().logout(request.cookies.get("smartclaim_auth"))
        await close_account_sessions(current["id"])
        clear_auth_cookies(response)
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
            if revision != "0002":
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
        service().audit(current["id"], "claim_read", claim_id)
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
        current = user(request)
        intake = service().hydrate(current, claim_id, server.IntakeSession)
        service().audit(current["id"], "packet_read", claim_id)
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
