from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Union

from firebase_admin import auth as firebase_auth
from google.cloud.firestore_v1 import FieldFilter

from app.core.firebase import get_firestore_client
from app.schemas.auth import RoleType, UserProfileResponse
from app.schemas.cases import CaseDetailResponse, UploadedDocumentItem

USERS_COL = "users"
CASES_COL = "cases"
AUDIT_COL = "audit_logs"


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


# ---------------- USERS & ROLES ----------------

def upsert_user_profile(
    uid: str,
    email: str,
    full_name: str,
    role: RoleType = "patient",
    department: Optional[str] = None,
) -> Dict[str, Any]:
    db = get_firestore_client()
    now = _utc_now()
    doc_ref = db.collection(USERS_COL).document(uid)
    existing = doc_ref.get()
    created_at = existing.to_dict().get("created_at", now) if existing.exists else now

    profile = UserProfileResponse(
        uid=uid,
        email=email,
        full_name=full_name,
        role=role,
        department=department,
        is_active=True,
        created_at=created_at,
        updated_at=now,
    )
    payload = profile.model_dump()
    doc_ref.set(payload, merge=True)
    firebase_auth.set_custom_user_claims(uid, {"role": profile.role, "department": profile.department})
    return payload


def get_user_profile(uid: str) -> Optional[Dict[str, Any]]:
    doc = get_firestore_client().collection(USERS_COL).document(uid).get()
    if not doc.exists:
        return None
    return UserProfileResponse(**doc.to_dict()).model_dump()


def list_users(role: Optional[RoleType] = None) -> List[Dict[str, Any]]:
    ref = get_firestore_client().collection(USERS_COL)
    if role:
        ref = ref.where(filter=FieldFilter("role", "==", role))
    users = []
    for doc in ref.stream():
        data = doc.to_dict() or {}
        if "uid" not in data:
            data["uid"] = doc.id
        try:
            users.append(UserProfileResponse(**data).model_dump())
        except Exception:
            continue
    return users


def set_user_role(
    uid: str,
    role: RoleType,
    department: Optional[str] = None,
) -> Dict[str, Any]:
    db = get_firestore_client()
    doc_ref = db.collection(USERS_COL).document(uid)
    doc_ref.set(
        {"role": role, "department": department, "updated_at": _utc_now()},
        merge=True,
    )
    firebase_auth.set_custom_user_claims(uid, {"role": role, "department": department})
    return UserProfileResponse(**doc_ref.get().to_dict()).model_dump()


# ---------------- CASES ----------------

def create_case(
    patient_id: str,
    patient_uid: str,
    gcs_prefix: str,
    uploaded_documents: Optional[List[Union[UploadedDocumentItem, Dict[str, Any]]]] = None,
    department: Optional[str] = None,
    assigned_doctor_uid: Optional[str] = None,
) -> Dict[str, Any]:
    db = get_firestore_client()
    now = _utc_now()

    validated_docs = [
        d if isinstance(d, UploadedDocumentItem) else UploadedDocumentItem(**d)
        for d in (uploaded_documents or [])
    ]

    case = CaseDetailResponse(
        patient_id=patient_id,
        patient_uid=patient_uid,
        department=department,
        assigned_doctor_uid=assigned_doctor_uid,
        status="UPLOADED",
        gcs_prefix=gcs_prefix,
        uploaded_documents=validated_docs,
        created_at=now,
        updated_at=now,
    )
    payload = case.model_dump()
    db.collection(CASES_COL).document(patient_id).set(payload)
    return payload


def _normalize_case_doc(doc_id: str, raw: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Normalize legacy or partially populated case docs into a valid CaseDetailResponse dict."""
    if not raw:
        return None
    data = dict(raw)
    patient_id = data.get("patient_id") or doc_id
    now = _utc_now()
    created_at = data.get("created_at") or data.get("updated_at") or now
    updated_at = data.get("updated_at") or created_at
    data.setdefault("patient_id", patient_id)
    data.setdefault("patient_uid", data.get("created_by") or "legacy-unknown")
    data.setdefault("gcs_prefix", f"documents/{patient_id}/")
    data.setdefault("status", "UPLOADED")
    data["created_at"] = str(created_at)
    data["updated_at"] = str(updated_at)
    try:
        return CaseDetailResponse(**data).model_dump()
    except Exception:
        data["status"] = "UPLOADED"
        try:
            return CaseDetailResponse(**data).model_dump()
        except Exception:
            return None


def get_case(patient_id: str) -> Optional[Dict[str, Any]]:
    doc = get_firestore_client().collection(CASES_COL).document(patient_id).get()
    if not doc.exists:
        return None
    return _normalize_case_doc(doc.id, doc.to_dict())


def list_cases_for_patient(patient_uid: str) -> List[Dict[str, Any]]:
    ref = get_firestore_client().collection(CASES_COL).where(
        filter=FieldFilter("patient_uid", "==", patient_uid)
    )
    items = [_normalize_case_doc(doc.id, doc.to_dict()) for doc in ref.stream()]
    return [item for item in items if item is not None]


def list_cases_for_doctor(doctor_uid: str, department: Optional[str] = None) -> List[Dict[str, Any]]:
    """Return cases assigned directly to the doctor OR allocated to their department."""
    col = get_firestore_client().collection(CASES_COL)
    results: Dict[str, Dict[str, Any]] = {}

    for doc in col.where(filter=FieldFilter("assigned_doctor_uid", "==", doctor_uid)).stream():
        norm = _normalize_case_doc(doc.id, doc.to_dict())
        if norm is not None:
            results[doc.id] = norm

    if department:
        for doc in col.where(filter=FieldFilter("department", "==", department)).stream():
            norm = _normalize_case_doc(doc.id, doc.to_dict())
            if norm is not None:
                results[doc.id] = norm

    return list(results.values())


def list_all_cases() -> List[Dict[str, Any]]:
    items = [
        _normalize_case_doc(doc.id, doc.to_dict())
        for doc in get_firestore_client().collection(CASES_COL).stream()
    ]
    return [item for item in items if item is not None]


def update_case_report_draft(
    patient_id: str,
    report_updates: Dict[str, Any],
    editor_uid: str,
) -> Dict[str, Any]:
    db = get_firestore_client()
    doc_ref = db.collection(CASES_COL).document(patient_id)
    doc_ref.set(
        {
            "report_draft": report_updates,
            "status": "UNDER_REVIEW",
            "last_edited_by": editor_uid,
            "updated_at": _utc_now(),
        },
        merge=True,
    )
    raw = doc_ref.get().to_dict() or {}
    try:
        return CaseDetailResponse(**raw).model_dump()
    except Exception:
        return raw


def finalize_case_report(
    patient_id: str,
    final_report: Dict[str, Any],
    doctor_uid: str,
) -> Dict[str, Any]:
    db = get_firestore_client()
    now = _utc_now()
    doc_ref = db.collection(CASES_COL).document(patient_id)
    doc_ref.set(
        {
            "report_final": final_report,
            "status": "FINALIZED",
            "finalized_at": now,
            "finalized_by": doctor_uid,
            "updated_at": now,
        },
        merge=True,
    )
    raw = doc_ref.get().to_dict() or {}
    try:
        return CaseDetailResponse(**raw).model_dump()
    except Exception:
        return raw



def update_case_processing_data(
    patient_id: str,
    status: str,
    processed_data: Optional[Dict[str, Any]] = None,
    report_draft: Optional[Dict[str, Any]] = None,
    department: Optional[str] = None,
) -> Dict[str, Any]:
    db = get_firestore_client()
    doc_ref = db.collection(CASES_COL).document(patient_id)
    updates: Dict[str, Any] = {"status": status, "updated_at": _utc_now()}
    if processed_data is not None:
        updates["processed_data"] = processed_data
    if report_draft is not None:
        updates["report_draft"] = report_draft
    if department is not None:
        updates["department"] = department
    doc_ref.set(updates, merge=True)
    raw = doc_ref.get().to_dict() or {}
    try:
        return CaseDetailResponse(**raw).model_dump()
    except Exception:
        return raw


# ---------------- AUDIT LOGS ----------------

def write_audit_log(
    actor_uid: str,
    actor_role: RoleType,
    action: str,
    resource_id: str,
    metadata: Optional[Dict[str, Any]] = None,
) -> None:
    get_firestore_client().collection(AUDIT_COL).add(
        {
            "actor_uid": actor_uid,
            "actor_role": actor_role,
            "action": action,
            "resource_id": resource_id,
            "metadata": metadata or {},
            "timestamp": _utc_now(),
        }
    )


def get_db():
    """Return the active Firestore client."""
    for name in ("get_firestore_client", "_get_firestore_client", "get_client", "_get_client"):
        fn = globals().get(name)
        if callable(fn):
            return fn()
    for name in ("db", "_db", "client", "_client"):
        obj = globals().get(name)
        if obj is not None:
            return obj
    from google.cloud import firestore
    return firestore.Client()
