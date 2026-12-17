import logging
from datetime import timedelta
from typing import Any, Dict, List

from fastapi import APIRouter, Depends, HTTPException
from google.cloud import storage

from app.dependencies.auth import CurrentUser, require_roles
from app.schemas.cases import (
    AssignCaseRequest,
    CaseDetailResponse,
    CaseStatusResponse,
    ReportDraftUpdateRequest,
    ReportFinalizeRequest,
)
from app.services import firestore_service

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/cases", tags=["Cases"])


def _attach_signed_urls(case_data: Dict[str, Any], ttl_minutes: int = 15) -> Dict[str, Any]:
    """Generate short-lived GCS signed URLs for uploaded_documents."""
    docs = case_data.get("uploaded_documents") or []
    if not docs:
        return case_data

    client = storage.Client()
    enriched = []
    for item in docs:
        doc_copy = dict(item)
        gcs_uri = doc_copy.get("gcs_uri", "")
        if gcs_uri.startswith("gs://"):
            try:
                bucket_name, blob_path = gcs_uri[5:].split("/", 1)
                blob = client.bucket(bucket_name).blob(blob_path)
                doc_copy["signed_url"] = blob.generate_signed_url(
                    version="v4",
                    expiration=timedelta(minutes=ttl_minutes),
                    method="GET",
                )
            except Exception as exc:
                logger.debug("Signed URL skipped for %s: %s", gcs_uri, exc)
                doc_copy["signed_url"] = None
        enriched.append(doc_copy)

    updated = dict(case_data)
    updated["uploaded_documents"] = enriched
    return updated


def _assert_doctor_case_access(case_data: Dict[str, Any], user: CurrentUser) -> None:
    if user.role == "admin":
        return
    is_assigned = case_data.get("assigned_doctor_uid") == user.uid
    in_dept = bool(user.department and case_data.get("department") == user.department)
    if not (is_assigned or in_dept):
        raise HTTPException(
            status_code=403,
            detail={"error": "FORBIDDEN", "message": "Case is not assigned to you or your department."},
        )


def _build_patient_status(case_data: Dict[str, Any]) -> CaseStatusResponse:
    """Return patient-safe status + plain-language doctor guidance once FINALIZED (no internal PV jargon)."""
    enriched = _attach_signed_urls(case_data)
    if enriched.get("status") == "FINALIZED":
        rf = enriched.get("report_final") or {}
        pd = enriched.get("processed_data") or {}
        if not isinstance(rf, dict):
            rf = {}
        if not isinstance(pd, dict):
            pd = {}

        # Extract drug & symptoms from processed_data / report_final
        tri = pd.get("triangulation") or pd.get("extraction") or {}
        cs = tri.get("consolidated_summary") if isinstance(tri, dict) else {}
        if not isinstance(cs, dict):
            cs = {}

        suspected_med = (
            rf.get("suspected_drug_brand")
            or cs.get("suspected_drug_brand")
            or "your reported medication"
        )
        symptoms = cs.get("reported_adverse_events") or rf.get("reported_adverse_events") or []
        if not isinstance(symptoms, list):
            symptoms = [str(symptoms)]

        # Translate causality into plain patient language (hide Naranjo / WHO-UMC / ICSR terms)
        override = str(rf.get("clinician_causality_override") or "").lower()
        nar_cat = str(
            ((pd.get("naranjo") or {}).get("naranjo_assessment") or {}).get("category")
            or ((rf.get("naranjo_assessment") or {}).get("category"))
            or ""
        ).lower()
        who_cat = str(
            ((pd.get("triage") or {}).get("who_umc_assessment") or {}).get("category")
            or ((rf.get("who_umc_assessment") or {}).get("category"))
            or ""
        ).lower()
        combined_cat = override or who_cat or nar_cat

        if any(k in combined_cat for k in ("certain", "definite")):
            likelihood = "Very likely related to this medicine"
            explanation = (
                f"Based on your medical records and symptom timing, your doctor concluded that your symptoms "
                f"are very likely a reaction to {suspected_med}."
            )
        elif any(k in combined_cat for k in ("probable", "likely")):
            likelihood = "Likely related to this medicine"
            explanation = (
                f"Your symptoms started shortly after taking {suspected_med} and are not better explained by "
                f"your other regular medicines or underlying condition. Your doctor considers it likely that "
                f"{suspected_med} caused this reaction."
            )
        elif "possible" in combined_cat:
            likelihood = "Possibly related to this medicine"
            explanation = (
                f"{suspected_med} may have contributed to your symptoms, though other factors could also be "
                f"involved. Your doctor recommends careful monitoring and follow-up."
            )
        elif "unlikely" in combined_cat:
            likelihood = "Unlikely to be caused by this medicine"
            explanation = (
                f"Based on the available records, your doctor feels your symptoms are less likely to be caused "
                f"directly by {suspected_med}, though you should still follow up if symptoms persist."
            )
        else:
            likelihood = "Reviewed by your doctor"
            explanation = (
                f"Your doctor has reviewed your uploaded records and symptom timeline for {suspected_med}."
            )

        # Check for allergy / critical safety flags and translate to plain English
        flags = rf.get("clinical_safety_flags") or (pd.get("icsr") or {}).get("clinical_safety_flags") or []
        allergy_alert = None
        if isinstance(flags, list):
            for fl in flags:
                if isinstance(fl, dict) and "ALLERGY" in str(fl.get("flag_code", "")).upper():
                    allergy_alert = (
                        f"Your medical history indicates a previous allergy/sensitivity that conflicts with "
                        f"{suspected_med}. Avoid taking this medicine or similar antibiotics in the same family "
                        f"unless explicitly cleared by a doctor."
                    )
                    break

        # Build detailed, actionable next steps for the patient
        next_steps = []
        custom_action = (rf.get("recommended_clinical_action") or "").strip()
        if custom_action:
            next_steps.append(custom_action)

        if any(k in combined_cat for k in ("certain", "definite", "probable", "likely")) or allergy_alert:
            next_steps.extend([
                f"Do not take any further doses of {suspected_med} unless your prescribing doctor specifically instructs you to.",
                "Contact your prescribing doctor promptly to get a safe alternative medication for your original condition.",
                "Inform every doctor and pharmacist you visit about this reaction so your allergy record is updated.",
                "Keep a note of the medicine name and your symptoms for future medical visits.",
            ])
        else:
            next_steps.extend([
                f"Check with your prescribing doctor before stopping or changing {suspected_med}.",
                "Track whether your symptoms improve or worsen over the next 24–48 hours and share updates at your follow-up visit.",
            ])

        # Only show dedicated patient-facing message (never internal Naranjo/regulatory notes)
        patient_msg = (rf.get("patient_facing_guidance") or "").strip() or None

        enriched["doctor_summary"] = {
            "department": rf.get("reviewed_by_department") or enriched.get("department"),
            "suspected_medicine": suspected_med,
            "reported_symptoms": symptoms,
            "reaction_likelihood": likelihood,
            "reaction_explanation": explanation,
            "allergy_alert": allergy_alert,
            "what_to_do_next": next_steps,
            "doctor_message": patient_msg,
            "emergency_signs": [
                "Trouble breathing, wheezing, or tightness in your chest or throat",
                "Swelling of your face, lips, tongue, or throat",
                "Rapidly spreading rash, hives, blistering, or peeling skin",
                "Severe dizziness, fainting, or a fast heartbeat",
            ],
            "finalized_at": enriched.get("finalized_at"),
        }
    return CaseStatusResponse(**enriched)


@router.get("/my-cases", response_model=List[CaseStatusResponse])
def get_my_cases(user: CurrentUser = Depends(require_roles("patient"))):
    cases = firestore_service.list_cases_for_patient(user.uid)
    return [_build_patient_status(c) for c in cases]


@router.get("/{patient_id}/status", response_model=CaseStatusResponse)
def get_case_status(
    patient_id: str,
    user: CurrentUser = Depends(require_roles("patient", "admin")),
):
    case_data = firestore_service.get_case(patient_id)
    if not case_data:
        raise HTTPException(status_code=404, detail={"error": "CASE_NOT_FOUND"})
    if user.role == "patient" and case_data.get("patient_uid") != user.uid:
        raise HTTPException(status_code=403, detail={"error": "FORBIDDEN"})
    return _build_patient_status(case_data)


@router.get("/assigned", response_model=List[CaseDetailResponse])
def get_assigned_cases(user: CurrentUser = Depends(require_roles("doctor", "admin"))):
    if user.role == "doctor":
        prof = firestore_service.get_user_profile(user.uid) or {}
        if prof.get("verification_status", "verified") != "verified":
            raise HTTPException(
                status_code=403,
                detail={"error": "DOCTOR_NOT_VERIFIED", "message": "Your doctor account is pending Admin verification."},
            )
    try:
        _auto_assign_unassigned_cases()
    except Exception:
        pass
    if user.role == "admin":
        cases = firestore_service.list_all_cases()
    else:
        cases = firestore_service.list_cases_for_doctor(user.uid, user.department)
    return [CaseDetailResponse(**_attach_signed_urls(c)) for c in cases]


@router.get("/{patient_id}", response_model=CaseDetailResponse)
def get_case_detail(
    patient_id: str,
    user: CurrentUser = Depends(require_roles("doctor", "admin")),
):
    case_data = firestore_service.get_case(patient_id)
    if not case_data:
        raise HTTPException(status_code=404, detail={"error": "CASE_NOT_FOUND"})
    _assert_doctor_case_access(case_data, user)
    return CaseDetailResponse(**_attach_signed_urls(case_data))


@router.patch("/{patient_id}/report", response_model=CaseDetailResponse)
def update_draft_report(
    patient_id: str,
    body: ReportDraftUpdateRequest,
    user: CurrentUser = Depends(require_roles("doctor", "admin")),
):
    case_data = firestore_service.get_case(patient_id)
    if not case_data:
        raise HTTPException(status_code=404, detail={"error": "CASE_NOT_FOUND"})
    _assert_doctor_case_access(case_data, user)
    if case_data.get("status") == "FINALIZED" and user.role != "admin":
        raise HTTPException(
            status_code=409,
            detail={"error": "CASE_ALREADY_FINALIZED", "message": "Finalized reports are read-only."},
        )

    updated = firestore_service.update_case_report_draft(
        patient_id=patient_id,
        report_updates=body.report_draft,
        editor_uid=user.uid,
    )
    firestore_service.write_audit_log(
        actor_uid=user.uid,
        actor_role=user.role,
        action="REPORT_DRAFT_UPDATED",
        resource_id=patient_id,
    )
    return CaseDetailResponse(**_attach_signed_urls(updated))


@router.post("/{patient_id}/finalize", response_model=CaseDetailResponse)
def finalize_report(
    patient_id: str,
    body: ReportFinalizeRequest,
    user: CurrentUser = Depends(require_roles("doctor", "admin")),
):
    case_data = firestore_service.get_case(patient_id)
    if not case_data:
        raise HTTPException(status_code=404, detail={"error": "CASE_NOT_FOUND"})
    _assert_doctor_case_access(case_data, user)
    if case_data.get("status") == "FINALIZED" and user.role != "admin":
        raise HTTPException(status_code=409, detail={"error": "CASE_ALREADY_FINALIZED"})

    finalized = firestore_service.finalize_case_report(
        patient_id=patient_id,
        final_report=body.report_final,
        doctor_uid=user.uid,
    )
    firestore_service.write_audit_log(
        actor_uid=user.uid,
        actor_role=user.role,
        action="REPORT_FINALIZED",
        resource_id=patient_id,
    )
    return CaseDetailResponse(**_attach_signed_urls(finalized))


@router.post("/{patient_id}/assign", response_model=CaseDetailResponse)
def assign_case(
    patient_id: str,
    body: AssignCaseRequest,
    admin: CurrentUser = Depends(require_roles("admin")),
):
    case_data = firestore_service.get_case(patient_id)
    if not case_data:
        raise HTTPException(status_code=404, detail={"error": "CASE_NOT_FOUND"})

    db = firestore_service.get_firestore_client()
    doc_ref = db.collection(firestore_service.CASES_COL).document(patient_id)
    doc_ref.set(
        {
            "department": body.department,
            "assigned_doctor_uid": body.assigned_doctor_uid,
            "updated_at": firestore_service._utc_now(),
        },
        merge=True,
    )
    firestore_service.write_audit_log(
        actor_uid=admin.uid,
        actor_role=admin.role,
        action="ASSIGN_CASE",
        resource_id=patient_id,
        metadata={"department": body.department, "assigned_doctor_uid": body.assigned_doctor_uid},
    )
    return CaseDetailResponse(**_attach_signed_urls(doc_ref.get().to_dict()))


DEPARTMENT_KEYWORDS = {
    "Immunology & Allergy": ["allergy", "anaphylaxis", "hives", "urticaria", "angioedema", "penicillin", "amoxyclav", "rash", "swelling"],
    "Dermatology": ["rash", "itching", "blister", "erythema", "skin", "eczema", "stevens-johnson"],
    "Cardiology": ["chest pain", "palpitation", "arrhythmia", "hypertension", "bp", "heart", "tachycardia", "bradycardia"],
    "Neurology": ["seizure", "headache", "migraine", "dizziness", "tremor", "neuropathy", "stroke", "numbness"],
    "Gastroenterology": ["nausea", "vomiting", "diarrhea", "abdominal", "liver", "hepatitis", "gastritis", "ulcer"],
    "Pulmonology": ["asthma", "wheezing", "cough", "dyspnea", "shortness of breath", "lung", "bronchospasm"],
    "Endocrinology": ["diabetes", "glucose", "thyroid", "insulin", "hypoglycemia", "hormone"],
    "Nephrology": ["kidney", "renal", "creatinine", "urine", "edema", "nephritis"],
    "Oncology": ["chemo", "tumor", "cancer", "neutropenia", "oncology"],
}


def _infer_department(case_doc: Dict[str, Any]) -> str:
    if case_doc.get("department"):
        return case_doc["department"]
    blob = str(case_doc.get("processed_data") or "") + " " + str(case_doc.get("report_draft") or "")
    blob_lower = blob.lower()
    for dept, kws in DEPARTMENT_KEYWORDS.items():
        if any(kw in blob_lower for kw in kws):
            return dept
    return "General Medicine"


def _auto_assign_unassigned_cases() -> int:
    """Silently assign all unassigned non-finalized cases to the least-loaded verified doctor in the matching department."""
    db = firestore_service.get_db() if hasattr(firestore_service, "get_db") else firestore_service._get_db()
    doctors = [
        u for u in firestore_service.list_users(role="doctor")
        if u.get("verification_status", "verified") == "verified"
    ]
    if not doctors:
        return 0

    # Count current load per doctor
    all_cases = [doc.to_dict() for doc in db.collection("cases").stream()]
    load_map = {d["uid"]: 0 for d in doctors}
    for c in all_cases:
        duid = c.get("assigned_doctor_uid")
        if duid in load_map and c.get("status") != "FINALIZED":
            load_map[duid] += 1

    assigned_count = 0
    assignments = []
    for c in all_cases:
        if c.get("assigned_doctor_uid") or c.get("status") == "FINALIZED":
            continue
        dept = _infer_department(c)
        dept_docs = [d for d in doctors if (d.get("department") or "").lower() == dept.lower()]
        pool = dept_docs if dept_docs else doctors
        chosen = min(pool, key=lambda d: load_map.get(d["uid"], 0))

        firestore_service.assign_case(
            patient_id=c["patient_id"],
            department=chosen.get("department") or dept,
            assigned_doctor_uid=chosen["uid"],
        )
        load_map[chosen["uid"]] = load_map.get(chosen["uid"], 0) + 1
        assigned_count += 1
        assignments.append({
            "patient_id": c["patient_id"],
            "department": chosen.get("department") or dept,
            "doctor_name": chosen.get("full_name"),
        })

    return assigned_count
