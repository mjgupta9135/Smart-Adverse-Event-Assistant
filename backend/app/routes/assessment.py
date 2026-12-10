from fastapi import APIRouter, status

from app.schemas.assessment import (
    ClinicalTriageResponse,
    NaranjoAssessmentResponse,
)
from app.services.naranjo_service import naranjo_assessment_service
from app.services.triage_service import clinical_triage_service
from app.schemas.assessment import (
    ClinicalTriageResponse,
    ICSRMasterAssessmentResponse,
    NaranjoAssessmentResponse,
)
from app.services.icsr_service import icsr_draft_service

router = APIRouter(prefix="/assessment", tags=["Pharmacovigilance Assessment"])


@router.post(
    "/{patient_id}/naranjo",
    response_model=NaranjoAssessmentResponse,
    status_code=status.HTTP_200_OK,
)
async def run_naranjo_assessment(patient_id: str):
    """Sprint 5 (1/3): Hybrid AI + Deterministic Python Naranjo ADR Probability Scale."""
    return naranjo_assessment_service.evaluate_naranjo(patient_id=patient_id)


@router.get(
    "/{patient_id}/naranjo",
    response_model=NaranjoAssessmentResponse,
    status_code=status.HTTP_200_OK,
)
async def get_naranjo_assessment(patient_id: str):
    """Retrieve saved naranjo_assessment.json directly from GCS (zero LLM cost)."""
    return naranjo_assessment_service.get_saved_naranjo(patient_id=patient_id)


@router.post(
    "/{patient_id}/triage",
    response_model=ClinicalTriageResponse,
    status_code=status.HTTP_200_OK,
)
async def run_clinical_triage(patient_id: str):
    """Sprint 5 (2/3): WHO-UMC causality & ICH E2A seriousness triage with deterministic guardrails."""
    return clinical_triage_service.run_clinical_triage(patient_id=patient_id)


@router.get(
    "/{patient_id}/triage",
    response_model=ClinicalTriageResponse,
    status_code=status.HTTP_200_OK,
)
async def get_clinical_triage(patient_id: str):
    """Retrieve saved clinical_triage.json directly from GCS (zero LLM cost)."""
    return clinical_triage_service.get_saved_triage(patient_id=patient_id)


@router.post(
    "/{patient_id}/icsr",
    response_model=ICSRMasterAssessmentResponse,
    status_code=status.HTTP_200_OK,
)
async def run_icsr_master_assessment(patient_id: str):
    """Sprint 5 (3/3): Generate ICH E2B(R3)-aligned ICSR draft and consolidate master assessment.json."""
    return icsr_draft_service.generate_icsr_assessment(patient_id=patient_id)


@router.get(
    "/{patient_id}/icsr",
    response_model=ICSRMasterAssessmentResponse,
    status_code=status.HTTP_200_OK,
)
async def get_icsr_master_assessment(patient_id: str):
    """Retrieve saved master assessment.json directly from GCS (zero LLM cost)."""
    return icsr_draft_service.get_saved_icsr_assessment(patient_id=patient_id)


@router.post(
    "/{patient_id}/run-all",
    response_model=ICSRMasterAssessmentResponse,
    status_code=status.HTTP_200_OK,
)
async def run_full_pv_assessment(patient_id: str):
    """One-click Sprint 5 orchestrator: Naranjo (1/3) -> Triage (2/3) -> ICSR Master Assessment (3/3)."""
    return icsr_draft_service.run_full_assessment_pipeline(patient_id=patient_id)