"""Safe operational diagnostics; exception payloads can contain credentials/PII."""
from dataclasses import dataclass
import asyncio
import logging
import traceback
import uuid


@dataclass(frozen=True)
class Failure:
    code: str
    message: str
    retry_after: int = 0
    http_status: int | None = None


def classify_failure(exc: Exception) -> Failure:
    code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    if code is None:
        code = getattr(getattr(exc, "response", None), "status_code", None)
    status = getattr(exc, "status", None)
    if code == 429 or status == "RESOURCE_EXHAUSTED":
        return Failure("provider_quota", "The AI service has reached its usage limit. Your conversation remains in this session. Please try again shortly.", 30, 429)
    if code in {401, 403}:
        return Failure("provider_access", "The AI service could not connect. Please check the server's API credentials and model access.", 30, code)
    if code == 400:
        return Failure("provider_request", "The AI service couldn't process this request. Please check the server's model and SDK settings.", 30, 400)
    if code == 404:
        return Failure("provider_model", "The configured AI model is unavailable. Please check the server's model settings.", 30, 404)
    if isinstance(exc, (TimeoutError, asyncio.TimeoutError)):
        return Failure("provider_timeout", "The AI service took too long to respond. Your conversation remains in this session. Please retry.", 5)
    if code in {500, 502, 503, 504} or isinstance(exc, (ConnectionError, OSError)):
        return Failure("provider_unavailable", "The AI service is temporarily unavailable. Your conversation remains in this session. Please try again shortly.", 5, code if isinstance(code, int) else None)
    if isinstance(code, int) and 400 <= code < 600:
        return Failure("provider_handshake", f"The AI connection was rejected (HTTP {code}).", 5, code)
    return Failure("application_error", "We couldn't update your claim. Your conversation remains in this session. Please retry.")


def log_failure(logger: logging.Logger, operation: str, exc: Exception, failure: Failure) -> str:
    incident = uuid.uuid4().hex[:12]
    # Stack locations preserve debugging context without exception text, locals,
    # API response bodies, dialogue, images, or environment variables.
    frames = ";".join(f"{f.name}:{f.lineno}" for f in traceback.extract_tb(exc.__traceback__))
    logger.error("incident=%s operation=%s category=%s exception=%s status=%s frames=%s",
                 incident, operation, failure.code, type(exc).__name__, failure.http_status, frames)
    return incident


class RetryDeferred(Exception):
    def __init__(self, failure: Failure):
        self.failure = failure
        super().__init__(failure.code)
