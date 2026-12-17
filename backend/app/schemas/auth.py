from typing import Literal, Optional
from pydantic import BaseModel, EmailStr

RoleType = Literal["admin", "doctor", "patient"]
VerificationStatus = Literal["verified", "pending", "rejected"]


class UserRegisterRequest(BaseModel):
    full_name: str
    email: EmailStr
    requested_role: Optional[RoleType] = "patient"
    requested_department: Optional[str] = None


class SetUserRoleRequest(BaseModel):
    role: RoleType
    department: Optional[str] = None


class VerifyDoctorRequest(BaseModel):
    action: Literal["verify", "reject"] = "verify"
    department: Optional[str] = None


class UserProfileResponse(BaseModel):
    uid: str
    email: str
    full_name: str
    role: RoleType
    department: Optional[str] = None
    verification_status: VerificationStatus = "verified"
    is_active: bool = True
    created_at: Optional[str] = None
    updated_at: Optional[str] = None
