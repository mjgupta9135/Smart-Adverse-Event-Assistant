from typing import Optional
from fastapi import APIRouter, File, UploadFile, status
from fastapi.responses import Response

from app.schemas.document import (
    DocumentListResponse,
    DocumentMetadata,
    DocumentType,
    PatientBundleUploadResponse,
)
from app.services.gcs_service import gcs_service
from app.utils.exceptions import AppException

router = APIRouter(prefix="/documents", tags=["Documents"])


@router.post(
    "/upload",
    response_model=PatientBundleUploadResponse,
    status_code=status.HTTP_201_CREATED,
)
async def upload_patient_documents(
    medical_history: Optional[UploadFile] = File(None, description="Medical history report"),
    prescription_or_bill: Optional[UploadFile] = File(None, description="Medical prescription or bill"),
    medicine_photo: Optional[UploadFile] = File(None, description="Medicine photo"),
    audio_description: Optional[UploadFile] = File(None, description="Audio description"),
):
    provided = {
        DocumentType.MEDICAL_HISTORY: medical_history,
        DocumentType.PRESCRIPTION_OR_BILL: prescription_or_bill,
        DocumentType.MEDICINE_PHOTO: medicine_photo,
        DocumentType.AUDIO_DESCRIPTION: audio_description,
    }

    missing = [doc_type.value for doc_type, upload in provided.items() if upload is None]
    if missing:
        raise AppException(
            message=f"Please upload all four required documents. Missing: {', '.join(missing)}",
            status_code=status.HTTP_400_BAD_REQUEST,
            error_code="MISSING_REQUIRED_DOCUMENTS",
            details={"missing_documents": missing},
        )

    files_payload = {}
    for doc_type, upload in provided.items():
        content = await upload.read()
        files_payload[doc_type] = (
            upload.filename or f"{doc_type.value}_file",
            content,
            upload.content_type or "application/octet-stream",
        )

    patient_id, uploaded_docs = gcs_service.upload_patient_bundle(files_payload)

    return PatientBundleUploadResponse(
        message="All four documents uploaded successfully",
        patient_id=patient_id,
        count=len(uploaded_docs),
        documents=[DocumentMetadata(**doc) for doc in uploaded_docs],
    )


@router.get("/{patient_id}", response_model=DocumentListResponse)
async def list_patient_documents(patient_id: str):
    docs = gcs_service.list_documents(patient_id=patient_id)
    return DocumentListResponse(
        patient_id=patient_id,
        count=len(docs),
        documents=[DocumentMetadata(**doc) for doc in docs],
    )


@router.get("/{patient_id}/files/{stored_filename}")
async def download_patient_document(patient_id: str, stored_filename: str):
    content, content_type, filename = gcs_service.download_document(
        patient_id=patient_id,
        stored_filename=stored_filename,
    )
    return Response(
        content=content,
        media_type=content_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )