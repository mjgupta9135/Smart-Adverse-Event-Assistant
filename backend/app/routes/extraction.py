from fastapi import APIRouter, Depends, HTTPException, status

from app.dependencies.auth import CurrentUser, require_roles
from app.schemas.extraction import (
    AudioDescriptionExtractionResponse,
    MedicalHistoryExtractionResponse,
    MedicinePhotoExtractionResponse,
    PrescriptionBillExtractionResponse,
    TriangulatedCaseResponse,
)
from app.services import firestore_service
from app.services.gemini_service import gemini_extraction_service
from app.services.triangulation_service import triangulation_service

router = APIRouter(prefix="/extraction", tags=["AI Extraction"])


def _assert_extraction_access(patient_id: str, user: CurrentUser) -> None:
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
    "/{patient_id}/medical-history",
    response_model=MedicalHistoryExtractionResponse,
    status_code=status.HTTP_200_OK,
)
async def extract_patient_medical_history(
    patient_id: str,
    user: CurrentUser = Depends(require_roles("doctor", "admin")),
):
    """Step 1/4: Extract structured clinical data from the patient's medical history report."""
    _assert_extraction_access(patient_id, user)
    return gemini_extraction_service.extract_medical_history(patient_id=patient_id)


@router.get(
    "/{patient_id}/medical-history",
    response_model=MedicalHistoryExtractionResponse,
    status_code=status.HTTP_200_OK,
)
async def get_patient_medical_history_extraction(
    patient_id: str,
    user: CurrentUser = Depends(require_roles("doctor", "admin")),
):
    """Retrieve previously extracted medical history JSON from GCS."""
    _assert_extraction_access(patient_id, user)
    return gemini_extraction_service.get_saved_medical_history(patient_id=patient_id)


@router.post(
    "/{patient_id}/prescription-bill",
    response_model=PrescriptionBillExtractionResponse,
    status_code=status.HTTP_200_OK,
)
async def extract_patient_prescription_bill(
    patient_id: str,
    user: CurrentUser = Depends(require_roles("doctor", "admin")),
):
    """Step 2/4: Extract structured medication and invoice data from prescription/bill."""
    _assert_extraction_access(patient_id, user)
    return gemini_extraction_service.extract_prescription_bill(patient_id=patient_id)


@router.get(
    "/{patient_id}/prescription-bill",
    response_model=PrescriptionBillExtractionResponse,
    status_code=status.HTTP_200_OK,
)
async def get_patient_prescription_bill_extraction(
    patient_id: str,
    user: CurrentUser = Depends(require_roles("doctor", "admin")),
):
    """Retrieve previously extracted prescription/bill JSON from GCS."""
    _assert_extraction_access(patient_id, user)
    return gemini_extraction_service.get_saved_prescription_bill(patient_id=patient_id)


@router.post(
    "/{patient_id}/medicine-photo",
    response_model=MedicinePhotoExtractionResponse,
    status_code=status.HTTP_200_OK,
)
async def extract_patient_medicine_photo(
    patient_id: str,
    user: CurrentUser = Depends(require_roles("doctor", "admin")),
):
    """Step 3/4: Extract drug identification and batch details from the medicine packaging photo."""
    _assert_extraction_access(patient_id, user)
    return gemini_extraction_service.extract_medicine_photo(patient_id=patient_id)


@router.get(
    "/{patient_id}/medicine-photo",
    response_model=MedicinePhotoExtractionResponse,
    status_code=status.HTTP_200_OK,
)
async def get_patient_medicine_photo_extraction(
    patient_id: str,
    user: CurrentUser = Depends(require_roles("doctor", "admin")),
):
    """Retrieve previously extracted medicine photo JSON from GCS."""
    _assert_extraction_access(patient_id, user)
    return gemini_extraction_service.get_saved_medicine_photo(patient_id=patient_id)


@router.post(
    "/{patient_id}/audio-description",
    response_model=AudioDescriptionExtractionResponse,
    status_code=status.HTTP_200_OK,
)
async def extract_patient_audio_description(
    patient_id: str,
    user: CurrentUser = Depends(require_roles("doctor", "admin")),
):
    """Step 4/4: Transcribe, translate, and extract adverse event symptoms from patient audio."""
    _assert_extraction_access(patient_id, user)
    return gemini_extraction_service.extract_audio_description(patient_id=patient_id)


@router.get(
    "/{patient_id}/audio-description",
    response_model=AudioDescriptionExtractionResponse,
    status_code=status.HTTP_200_OK,
)
async def get_patient_audio_description_extraction(
    patient_id: str,
    user: CurrentUser = Depends(require_roles("doctor", "admin")),
):
    """Retrieve previously extracted audio description JSON from GCS."""
    _assert_extraction_access(patient_id, user)
    return gemini_extraction_service.get_saved_audio_description(patient_id=patient_id)


@router.post(
    "/{patient_id}/triangulate",
    response_model=TriangulatedCaseResponse,
    status_code=status.HTTP_200_OK,
)
async def triangulate_patient_extractions(
    patient_id: str,
    user: CurrentUser = Depends(require_roles("doctor", "admin")),
):
    """Step 5/5: Deterministic 4-way cross-document verification and clinical safety flagging."""
    _assert_extraction_access(patient_id, user)
    firestore_service.update_case_processing_data(patient_id=patient_id, status="PROCESSING")
    result = triangulation_service.triangulate_patient_case(patient_id=patient_id)
    payload = result.model_dump() if hasattr(result, "model_dump") else dict(result)
    firestore_service.update_case_processing_data(
        patient_id=patient_id,
        status="PROCESSING",
        processed_data=payload,
    )
    firestore_service.write_audit_log(
        actor_uid=user.uid,
        actor_role=user.role,
        action="EXTRACTION_TRIANGULATED",
        resource_id=patient_id,
    )
    return result


@router.get(
    "/{patient_id}/triangulate",
    response_model=TriangulatedCaseResponse,
    status_code=status.HTTP_200_OK,
)
async def get_patient_triangulated_case(
    patient_id: str,
    user: CurrentUser = Depends(require_roles("doctor", "admin")),
):
    """Retrieve saved master extraction.json from GCS."""
    _assert_extraction_access(patient_id, user)
    return triangulation_service.get_saved_triangulation(patient_id=patient_id)


@router.post(
    "/{patient_id}/run-all",
    response_model=TriangulatedCaseResponse,
    status_code=status.HTTP_200_OK,
)
async def run_full_patient_extraction(
    patient_id: str,
    user: CurrentUser = Depends(require_roles("doctor", "admin")),
):
    """One-click orchestrator: Run Steps 1-4 Gemini extractions + 4-way triangulation."""
    _assert_extraction_access(patient_id, user)
    firestore_service.update_case_processing_data(patient_id=patient_id, status="PROCESSING")
    result = triangulation_service.run_full_extraction_pipeline(patient_id=patient_id)
    payload = result.model_dump() if hasattr(result, "model_dump") else dict(result)
    firestore_service.update_case_processing_data(
        patient_id=patient_id,
        status="PROCESSING",
        processed_data=payload,
    )
    firestore_service.write_audit_log(
        actor_uid=user.uid,
        actor_role=user.role,
        action="EXTRACTION_COMPLETED",
        resource_id=patient_id,
    )
    return result
