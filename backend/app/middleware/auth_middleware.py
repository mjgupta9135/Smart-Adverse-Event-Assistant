import logging
import os
from typing import Iterable

from fastapi import Request
from fastapi.responses import JSONResponse
from firebase_admin import auth as firebase_auth
from starlette.middleware.base import BaseHTTPMiddleware

from app.core.firebase import init_firebase

logger = logging.getLogger(__name__)

PUBLIC_EXACT_PATHS = {
    "/",
    "/health",
    "/api/v1/health",
    "/docs",
    "/redoc",
    "/openapi.json",
    "/api/v1/auth/register",
}

PUBLIC_PREFIX_PATHS: Iterable[str] = (
    "/docs/",
    "/redoc/",
)


def _is_public_path(path: str) -> bool:
    if path in PUBLIC_EXACT_PATHS:
        return True
    return any(path.startswith(prefix) for prefix in PUBLIC_PREFIX_PATHS)


class FirebaseAuthMiddleware(BaseHTTPMiddleware):
    """Verify Firebase ID tokens on all non-public routes and attach request.state.user."""

    async def dispatch(self, request: Request, call_next):
        # Allow CORS preflight and public routes
        if request.method == "OPTIONS" or _is_public_path(request.url.path):
            return await call_next(request)

        # Optional bypass for local automated testing (default: false)
        if os.getenv("AUTH_ENABLED", "true").lower() != "true":
            request.state.user = {
                "uid": "dev-admin",
                "email": "dev-admin@local",
                "role": "admin",
                "department": None,
            }
            return await call_next(request)

        auth_header = request.headers.get("Authorization", "")
        if not auth_header.startswith("Bearer "):
            return JSONResponse(
                status_code=401,
                content={"error": "UNAUTHORIZED", "message": "Missing or invalid Authorization Bearer token."},
            )

        id_token = auth_header.split(" ", 1)[1].strip()
        try:
            init_firebase()
            decoded = firebase_auth.verify_id_token(id_token, check_revoked=True)
            request.state.user = {
                "uid": decoded["uid"],
                "email": decoded.get("email", ""),
                "role": decoded.get("role", "patient"),
                "department": decoded.get("department"),
            }
        except firebase_auth.RevokedIdTokenError:
            return JSONResponse(
                status_code=401,
                content={"error": "TOKEN_REVOKED", "message": "Session has been revoked. Please log in again."},
            )
        except firebase_auth.ExpiredIdTokenError:
            return JSONResponse(
                status_code=401,
                content={"error": "TOKEN_EXPIRED", "message": "Authentication token has expired."},
            )
        except Exception as exc:
            logger.warning("Firebase token verification failed: %s", exc)
            return JSONResponse(
                status_code=401,
                content={"error": "INVALID_TOKEN", "message": "Invalid authentication token."},
            )

        return await call_next(request)
