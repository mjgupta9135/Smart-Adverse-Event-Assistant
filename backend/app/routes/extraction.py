from fastapi import APIRouter, status

from app.schemas.extraction import (
    AudioDescriptionExtractionResponse,
    MedicalHistoryExtractionResponse,
    MedicinePhotoExtractionResponse,
    PrescriptionBillExtractionResponse,
    TriangulatedCaseResponse,
)
from app.services.gemini_service import gemini_extraction_service
from app.services.triangulation_service import triangulation_service

router = APIRouter(prefix="/extraction", tags=["AI Extraction"])


@router.post(
    "/{patient_id}/medical-history",
    response_model=MedicalHistoryExtractionResponse,
    status_code=status.HTTP_200_OK,
)
async def extract_patient_medical_history(patient_id: str):
    """Step 1/4: Extract structured clinical data from the patient's medical history report."""
    return gemini_extraction_service.extract_medical_history(patient_id=patient_id)


@router.get(
    "/{patient_id}/medical-history",
    response_model=MedicalHistoryExtractionResponse,
    status_code=status.HTTP_200_OK,
)
async def get_patient_medical_history_extraction(patient_id: str):
    """Retrieve previously extracted medical history JSON from GCS."""
    return gemini_extraction_service.get_saved_medical_history(patient_id=patient_id)


@router.post(
    "/{patient_id}/prescription-bill",
    response_model=PrescriptionBillExtractionResponse,
    status_code=status.HTTP_200_OK,
)
async def extract_patient_prescription_bill(patient_id: str):
    """Step 2/4: Extract structured medication and invoice data from prescription/bill."""
    return gemini_extraction_service.extract_prescription_bill(patient_id=patient_id)


@router.get(
    "/{patient_id}/prescription-bill",
    response_model=PrescriptionBillExtractionResponse,
    status_code=status.HTTP_200_OK,
)
async def get_patient_prescription_bill_extraction(patient_id: str):
    """Retrieve previously extracted prescription/bill JSON from GCS."""
    return gemini_extraction_service.get_saved_prescription_bill(patient_id=patient_id)


@router.post(
    "/{patient_id}/medicine-photo",
    response_model=MedicinePhotoExtractionResponse,
    status_code=status.HTTP_200_OK,
)
async def extract_patient_medicine_photo(patient_id: str):
    """Step 3/4: Extract drug identification and batch details from the medicine packaging photo."""
    return gemini_extraction_service.extract_medicine_photo(patient_id=patient_id)


@router.get(
    "/{patient_id}/medicine-photo",
    response_model=MedicinePhotoExtractionResponse,
    status_code=status.HTTP_200_OK,
)
async def get_patient_medicine_photo_extraction(patient_id: str):
    """Retrieve previously extracted medicine photo JSON from GCS."""
    return gemini_extraction_service.get_saved_medicine_photo(patient_id=patient_id)


@router.post(
    "/{patient_id}/audio-description",
    response_model=AudioDescriptionExtractionResponse,
    status_code=status.HTTP_200_OK,
)
async def extract_patient_audio_description(patient_id: str):
    """Step 4/4: Transcribe, translate, and extract adverse event symptoms from patient audio."""
    return gemini_extraction_service.extract_audio_description(patient_id=patient_id)


@router.get(
    "/{patient_id}/audio-description",
    response_model=AudioDescriptionExtractionResponse,
    status_code=status.HTTP_200_OK,
)
async def get_patient_audio_description_extraction(patient_id: str):
    """Retrieve previously extracted audio description JSON from GCS."""
    return gemini_extraction_service.get_saved_audio_description(patient_id=patient_id)


@router.post(
    "/{patient_id}/triangulate",
    response_model=TriangulatedCaseResponse,
    status_code=status.HTTP_200_OK,
)
async def triangulate_patient_extractions(patient_id: str):
    """Step 5/5: Deterministic 4-way cross-document verification and clinical safety flagging."""
    return triangulation_service.triangulate_patient_case(patient_id=patient_id)


@router.get(
    "/{patient_id}/triangulate",
    response_model=TriangulatedCaseResponse,
    status_code=status.HTTP_200_OK,
)
async def get_patient_triangulated_case(patient_id: str):
    """Retrieve saved master extraction.json from GCS."""
    return triangulation_service.get_saved_triangulation(patient_id=patient_id)


@router.post(
    "/{patient_id}/run-all",
    response_model=TriangulatedCaseResponse,
    status_code=status.HTTP_200_OK,
)
async def run_full_patient_extraction(patient_id: str):
    """One-click orchestrator: Run Steps 1-4 Gemini extractions + 4-way triangulation."""
    return triangulation_service.run_full_extraction_pipeline(patient_id=patient_id)
