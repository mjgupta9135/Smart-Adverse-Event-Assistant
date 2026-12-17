from datetime import datetime, timezone
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query

from app.dependencies.auth import CurrentUser, get_current_user, require_roles
from app.schemas.auth import (
    RoleType,
    SetUserRoleRequest,
    UserProfileResponse,
    UserRegisterRequest,
    VerifyDoctorRequest,
)
from app.services import firestore_service

router = APIRouter(prefix="/api/v1/auth", tags=["Auth & RBAC"])


@router.post("/sync-profile", response_model=UserProfileResponse)
def sync_profile(
    body: UserRegisterRequest,
    user: CurrentUser = Depends(get_current_user),
):
    """Create or update the logged-in user's Firestore profile after Firebase sign-up."""
    existing = firestore_service.get_user_profile(user.uid)

    if existing:
        role = existing["role"]
        department = existing.get("department")
        verification_status = existing.get("verification_status", "verified")
    else:
        if body.requested_role == "doctor":
            role = "doctor"
            department = (body.requested_department or "General Medicine").strip()
            verification_status = "pending"
        else:
            role = "patient"
            department = None
            verification_status = "verified"

    profile = firestore_service.upsert_user_profile(
        uid=user.uid,
        email=body.email,
        full_name=body.full_name,
        role=role,
        department=department,
    )

    # Persist verification_status in Firestore
    db = firestore_service.get_db() if hasattr(firestore_service, "get_db") else firestore_service._get_db()
    db.collection("users").document(user.uid).set(
        {"verification_status": verification_status}, merge=True
    )
    profile["verification_status"] = verification_status
    return UserProfileResponse(**profile)


@router.get("/me", response_model=UserProfileResponse)
def get_me(user: CurrentUser = Depends(get_current_user)):
    profile = firestore_service.get_user_profile(user.uid)
    if not profile:
        raise HTTPException(
            status_code=404,
            detail={"error": "PROFILE_NOT_FOUND", "message": "Call /api/v1/auth/sync-profile first."},
        )
    profile.setdefault("verification_status", "verified")
    return UserProfileResponse(**profile)


@router.get("/admin/users", response_model=List[UserProfileResponse])
def list_users(
    role: Optional[RoleType] = Query(default=None),
    _admin: CurrentUser = Depends(require_roles("admin")),
):
    users = firestore_service.list_users(role=role)
    for u in users:
        u.setdefault("verification_status", "verified")
    return [UserProfileResponse(**u) for u in users]


@router.patch("/admin/users/{uid}/role", response_model=UserProfileResponse)
def update_user_role(
    uid: str,
    body: SetUserRoleRequest,
    admin: CurrentUser = Depends(require_roles("admin")),
):
    if body.role == "doctor" and not body.department:
        raise HTTPException(
            status_code=400,
            detail={"error": "DEPARTMENT_REQUIRED", "message": "Doctors must be assigned a department."},
        )

    updated = firestore_service.set_user_role(uid=uid, role=body.role, department=body.department)
    db = firestore_service.get_db() if hasattr(firestore_service, "get_db") else firestore_service._get_db()
    db.collection("users").document(uid).set({"verification_status": "verified"}, merge=True)
    updated["verification_status"] = "verified"

    firestore_service.write_audit_log(
        actor_uid=admin.uid,
        actor_role=admin.role,
        action="SET_USER_ROLE",
        resource_id=uid,
        metadata={"role": body.role, "department": body.department},
    )
    return UserProfileResponse(**updated)


@router.post("/admin/doctors/{uid}/verify", response_model=UserProfileResponse)
def verify_doctor(
    uid: str,
    body: VerifyDoctorRequest,
    admin: CurrentUser = Depends(require_roles("admin")),
):
    """Admin approves or rejects a pending doctor registration."""
    profile = firestore_service.get_user_profile(uid)
    if not profile:
        raise HTTPException(status_code=404, detail={"error": "USER_NOT_FOUND", "message": "User not found."})

    new_status = "verified" if body.action == "verify" else "rejected"
    dept = body.department or profile.get("department") or "General Medicine"
    now = datetime.now(timezone.utc).isoformat()

    db = firestore_service.get_db() if hasattr(firestore_service, "get_db") else firestore_service._get_db()
    db.collection("users").document(uid).set(
        {
            "role": "doctor",
            "department": dept,
            "verification_status": new_status,
            "updated_at": now,
        },
        merge=True,
    )
    profile["role"] = "doctor"
    profile["department"] = dept
    profile["verification_status"] = new_status
    profile["updated_at"] = now

    firestore_service.write_audit_log(
        actor_uid=admin.uid,
        actor_role=admin.role,
        action=f"DOCTOR_{new_status.upper()}",
        resource_id=uid,
        metadata={"department": dept},
    )
    return UserProfileResponse(**profile)
