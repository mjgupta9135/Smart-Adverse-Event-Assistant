from typing import Literal, Optional

from fastapi import Depends, HTTPException, Request, Security
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel

RoleType = Literal["admin", "doctor", "patient"]

# Exposes the "Authorize" Bearer token input in Swagger UI (/docs)
_bearer_scheme = HTTPBearer(auto_error=False)


class CurrentUser(BaseModel):
    uid: str
    email: str = ""
    role: RoleType = "patient"
    department: Optional[str] = None


def get_current_user(
    request: Request,
    _creds: Optional[HTTPAuthorizationCredentials] = Security(_bearer_scheme),
) -> CurrentUser:
    user_data = getattr(request.state, "user", None)
    if not user_data:
        raise HTTPException(
            status_code=401,
            detail={"error": "UNAUTHORIZED", "message": "Authentication required."},
        )
    return CurrentUser(**user_data)


def require_roles(*allowed_roles: RoleType):
    """Route-level RBAC dependency: Depends(require_roles('admin', 'doctor'))."""
    def _checker(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
        if user.role not in allowed_roles:
            raise HTTPException(
                status_code=403,
                detail={
                    "error": "FORBIDDEN",
                    "message": f"Role '{user.role}' is not permitted to access this resource.",
                    "allowed_roles": list(allowed_roles),
                },
            )
        return user

    return _checker
