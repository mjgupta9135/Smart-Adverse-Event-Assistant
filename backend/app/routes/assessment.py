from fastapi import APIRouter, Depends, HTTPException, status

from app.dependencies.auth import CurrentUser, require_roles
from app.schemas.assessment import (
    ClinicalTriageResponse,
    ICSRMasterAssessmentResponse,
    NaranjoAssessmentResponse,
)
from app.services import firestore_service
from app.services.icsr_service import icsr_draft_service
from app.services.naranjo_service import naranjo_assessment_service
from app.services.triage_service import clinical_triage_service

router = APIRouter(prefix="/assessment", tags=["Pharmacovigilance Assessment"])


def _assert_assessment_access(patient_id: str, user: CurrentUser) -> None:
    if user.role == "admin":
        return
    case_data = firestore_service.get_case(patient_id)
    if not case_data:
        raise HTTPException(status_code=404, detail={"error": "CASE_NOT_FOUND"})
    is_assigned = case_data.get("assigned_doctor_uid") == user.uid
    in_dept = bool(user.department and case_data.get("department") == user.department)
    if not (is_assigned or in_dept):
        raise HTTPException(
            status_code=403,
            detail={"error": "FORBIDDEN", "message": "Case is not assigned to you or your department."},
        )


@router.post(
    "/{patient_id}/naranjo",
    response_model=NaranjoAssessmentResponse,
    status_code=status.HTTP_200_OK,
)
async def run_naranjo_assessment(
    patient_id: str,
    user: CurrentUser = Depends(require_roles("doctor", "admin")),
):
    """Sprint 5 (1/3): Hybrid AI + Deterministic Python Naranjo ADR Probability Scale."""
    _assert_assessment_access(patient_id, user)
    return naranjo_assessment_service.evaluate_naranjo(patient_id=patient_id)


@router.get(
    "/{patient_id}/naranjo",
    response_model=NaranjoAssessmentResponse,
    status_code=status.HTTP_200_OK,
)
async def get_naranjo_assessment(
    patient_id: str,
    user: CurrentUser = Depends(require_roles("doctor", "admin")),
):
    """Retrieve saved naranjo_assessment.json directly from GCS (zero LLM cost)."""
    _assert_assessment_access(patient_id, user)
    return naranjo_assessment_service.get_saved_naranjo(patient_id=patient_id)


@router.post(
    "/{patient_id}/triage",
    response_model=ClinicalTriageResponse,
    status_code=status.HTTP_200_OK,
)
async def run_clinical_triage(
    patient_id: str,
    user: CurrentUser = Depends(require_roles("doctor", "admin")),
):
    """Sprint 5 (2/3): WHO-UMC causality & ICH E2A seriousness triage with deterministic guardrails."""
    _assert_assessment_access(patient_id, user)
    return clinical_triage_service.run_clinical_triage(patient_id=patient_id)


@router.get(
    "/{patient_id}/triage",
    response_model=ClinicalTriageResponse,
    status_code=status.HTTP_200_OK,
)
async def get_clinical_triage(
    patient_id: str,
    user: CurrentUser = Depends(require_roles("doctor", "admin")),
):
    """Retrieve saved clinical_triage.json directly from GCS (zero LLM cost)."""
    _assert_assessment_access(patient_id, user)
    return clinical_triage_service.get_saved_triage(patient_id=patient_id)


@router.post(
    "/{patient_id}/icsr",
    response_model=ICSRMasterAssessmentResponse,
    status_code=status.HTTP_200_OK,
)
async def run_icsr_master_assessment(
    patient_id: str,
    user: CurrentUser = Depends(require_roles("doctor", "admin")),
):
    """Sprint 5 (3/3): Generate ICH E2B(R3)-aligned ICSR draft and consolidate master assessment.json."""
    _assert_assessment_access(patient_id, user)
    result = icsr_draft_service.generate_icsr_assessment(patient_id=patient_id)
    payload = result.model_dump() if hasattr(result, "model_dump") else dict(result)
    firestore_service.update_case_processing_data(
        patient_id=patient_id,
        status="READY_FOR_REVIEW",
        report_draft=payload,
    )
    firestore_service.write_audit_log(
        actor_uid=user.uid,
        actor_role=user.role,
        action="ICSR_DRAFT_GENERATED",
        resource_id=patient_id,
    )
    return result


@router.get(
    "/{patient_id}/icsr",
    response_model=ICSRMasterAssessmentResponse,
    status_code=status.HTTP_200_OK,
)
async def get_icsr_master_assessment(
    patient_id: str,
    user: CurrentUser = Depends(require_roles("doctor", "admin")),
):
    """Retrieve saved master assessment.json directly from GCS (zero LLM cost)."""
    _assert_assessment_access(patient_id, user)
    return icsr_draft_service.get_saved_icsr_assessment(patient_id=patient_id)


@router.post(
    "/{patient_id}/run-all",
    response_model=ICSRMasterAssessmentResponse,
    status_code=status.HTTP_200_OK,
)
async def run_full_pv_assessment(
    patient_id: str,
    user: CurrentUser = Depends(require_roles("doctor", "admin")),
):
    """One-click Sprint 5 orchestrator: Naranjo (1/3) -> Triage (2/3) -> ICSR Master Assessment (3/3)."""
    _assert_assessment_access(patient_id, user)
    firestore_service.update_case_processing_data(patient_id=patient_id, status="PROCESSING")
    result = icsr_draft_service.run_full_assessment_pipeline(patient_id=patient_id)
    payload = result.model_dump() if hasattr(result, "model_dump") else dict(result)
    firestore_service.update_case_processing_data(
        patient_id=patient_id,
        status="READY_FOR_REVIEW",
        report_draft=payload,
    )
    firestore_service.write_audit_log(
        actor_uid=user.uid,
        actor_role=user.role,
        action="ASSESSMENT_COMPLETED",
        resource_id=patient_id,
    )
    return result
