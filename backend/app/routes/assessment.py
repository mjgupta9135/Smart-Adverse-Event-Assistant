from fastapi import APIRouter, status

from app.schemas.assessment import NaranjoAssessmentResponse
from app.services.naranjo_service import naranjo_assessment_service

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
