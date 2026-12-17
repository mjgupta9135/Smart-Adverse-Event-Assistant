from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, UploadFile, status
from fastapi.responses import Response

from app.config.settings import settings
from app.dependencies.auth import CurrentUser, require_roles
from app.schemas.cases import UploadedDocumentItem
from app.schemas.document import (
    DocumentListResponse,
    DocumentMetadata,
    DocumentType,
    PatientBundleUploadResponse,
)
from app.services import firestore_service
from app.services.pipeline_service import run_automated_case_pipeline
from app.services.gcs_service import gcs_service
from app.services.model_armor_service import (
    MAX_DIRECT_IMAGE_BYTES,
    MAX_DIRECT_PDF_BYTES,
    screen_image_bytes,
    screen_pdf_bytes,
    screen_user_text,
)
from app.services.speech_service import MAX_AUDIO_BYTES, transcribe_audio_bytes
from app.utils.exceptions import AppException

router = APIRouter(prefix="/documents", tags=["Documents"])

DOC_TYPE_MAP = {
    DocumentType.MEDICAL_HISTORY.value: "medical_report",
    DocumentType.PRESCRIPTION_OR_BILL.value: "prescription_bill",
    DocumentType.MEDICINE_PHOTO.value: "medicine_image",
    DocumentType.AUDIO_DESCRIPTION.value: "audio_note",
}


def _assert_document_access(patient_id: str, user: CurrentUser) -> None:
    """Enforce case ownership for patients and assignment/department for doctors."""
    if user.role == "admin":
        return
    case_data = firestore_service.get_case(patient_id)
    if not case_data:
        raise HTTPException(status_code=404, detail={"error": "CASE_NOT_FOUND"})
    if user.role == "patient" and case_data.get("patient_uid") != user.uid:
        raise HTTPException(status_code=403, detail={"error": "FORBIDDEN"})
    if user.role == "doctor":
        is_assigned = case_data.get("assigned_doctor_uid") == user.uid
        in_dept = bool(user.department and case_data.get("department") == user.department)
        if not (is_assigned or in_dept):
            raise HTTPException(status_code=403, detail={"error": "FORBIDDEN"})


@router.post(
    "/upload",
    response_model=PatientBundleUploadResponse,
    status_code=status.HTTP_201_CREATED,
)
async def upload_patient_documents(
    background_tasks: BackgroundTasks,
    medical_history: Optional[UploadFile] = File(None, description="Medical history report"),
    prescription_or_bill: Optional[UploadFile] = File(None, description="Medical prescription or bill"),
    medicine_photo: Optional[UploadFile] = File(None, description="Medicine photo"),
    audio_description: Optional[UploadFile] = File(None, description="Audio description"),
    user: CurrentUser = Depends(require_roles("patient", "admin")),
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
        filename = upload.filename or f"{doc_type.value}_file"
        content_type = upload.content_type or "application/octet-stream"

        # Checkpoint 1 (Audio): Transcribe via Cloud STT v2 & screen via Model Armor before GCS
        if doc_type == DocumentType.AUDIO_DESCRIPTION:
            if len(content) > MAX_AUDIO_BYTES:
                raise AppException(
                    message=f"Audio '{filename}' exceeds the maximum allowed size of 9.5 MB.",
                    status_code=413,
                    error_code="AUDIO_SIZE_LIMIT_EXCEEDED",
                    details={"document_type": doc_type.value, "filename": filename, "file_size_bytes": len(content), "max_size_bytes": MAX_AUDIO_BYTES},
                )
            try:
                transcript = transcribe_audio_bytes(audio_bytes=content, filename=filename)
                if transcript:
                    screen_user_text(text=transcript, context=f"upload_{doc_type.value}", block_on_match=True)
            except HTTPException as exc:
                detail_dict = exc.detail if isinstance(exc.detail, dict) else {"reason": str(exc.detail)}
                if exc.status_code == 422:
                    raise AppException(
                        message=f"Audio '{doc_type.value}' was blocked by Responsible AI security screening.",
                        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                        error_code="MODEL_ARMOR_SAFETY_VIOLATION",
                        details={**detail_dict, "document_type": doc_type.value, "filename": filename},
                    )
                if exc.status_code in (400, 413):
                    raise AppException(
                        message=detail_dict.get("message", "Audio validation failed."),
                        status_code=exc.status_code,
                        error_code=detail_dict.get("error", "AUDIO_VALIDATION_ERROR"),
                        details={**detail_dict, "document_type": doc_type.value, "filename": filename},
                    )
                raise

        # Checkpoint 1 (Image): Screen medicine_photo bytes via Model Armor ('us') before GCS
        if doc_type == DocumentType.MEDICINE_PHOTO:
            if len(content) > MAX_DIRECT_IMAGE_BYTES:
                raise AppException(
                    message=f"Image '{filename}' exceeds the maximum allowed size of 3.99 MB. Please compress and re-upload.",
                    status_code=413,
                    error_code="IMAGE_SIZE_LIMIT_EXCEEDED",
                    details={"document_type": doc_type.value, "filename": filename, "file_size_bytes": len(content), "max_size_bytes": MAX_DIRECT_IMAGE_BYTES},
                )
            try:
                screen_image_bytes(image_bytes=content, context=f"upload_{doc_type.value}", block_on_match=True)
            except HTTPException as exc:
                detail_dict = exc.detail if isinstance(exc.detail, dict) else {"reason": str(exc.detail)}
                if exc.status_code == 422:
                    raise AppException(
                        message=f"Image '{doc_type.value}' was blocked by Responsible AI security screening.",
                        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                        error_code="MODEL_ARMOR_SAFETY_VIOLATION",
                        details={**detail_dict, "document_type": doc_type.value, "filename": filename},
                    )
                if exc.status_code in (400, 413):
                    raise AppException(
                        message=detail_dict.get("message", "Image validation failed."),
                        status_code=exc.status_code,
                        error_code=detail_dict.get("error", "IMAGE_VALIDATION_ERROR"),
                        details={**detail_dict, "document_type": doc_type.value, "filename": filename},
                    )
                raise

        # Checkpoint 1: Screen PDF bytes via Model Armor before writing to GCS
        if content_type == "application/pdf" or filename.lower().endswith(".pdf"):
            if len(content) > MAX_DIRECT_PDF_BYTES:
                raise AppException(
                    message=f"PDF '{filename}' exceeds the maximum allowed size of 3.99 MB. Please compress and re-upload.",
                    status_code=413,
                    error_code="PDF_SIZE_LIMIT_EXCEEDED",
                    details={
                        "document_type": doc_type.value,
                        "filename": filename,
                        "file_size_bytes": len(content),
                        "max_size_bytes": MAX_DIRECT_PDF_BYTES,
                    },
                )
            try:
                screen_pdf_bytes(
                    pdf_bytes=content,
                    context=f"upload_{doc_type.value}",
                    block_on_match=True,
                )
            except HTTPException as exc:
                if exc.status_code == 422:
                    detail_dict = (
                        exc.detail
                        if isinstance(exc.detail, dict)
                        else {"reason": str(exc.detail)}
                    )
                    raise AppException(
                        message=f"Document '{doc_type.value}' was blocked by Responsible AI security screening.",
                        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                        error_code="MODEL_ARMOR_SAFETY_VIOLATION",
                        details={
                            **detail_dict,
                            "document_type": doc_type.value,
                            "filename": filename,
                        },
                    )
                if exc.status_code in (400, 413):
                    detail_dict = (
                        exc.detail
                        if isinstance(exc.detail, dict)
                        else {"reason": str(exc.detail)}
                    )
                    raise AppException(
                        message=detail_dict.get("message", "PDF validation failed."),
                        status_code=exc.status_code,
                        error_code=detail_dict.get("error", "PDF_VALIDATION_ERROR"),
                        details={
                            **detail_dict,
                            "document_type": doc_type.value,
                            "filename": filename,
                        },
                    )
                raise AppException(
                    message=str(exc.detail),
                    status_code=exc.status_code,
                    error_code="MODEL_ARMOR_UNAVAILABLE",
                )

        files_payload[doc_type] = (
            filename,
            content,
            content_type,
        )

    patient_id, uploaded_docs = gcs_service.upload_patient_bundle(files_payload)

    # Create Firestore case with uploaded_documents metadata
    now_iso = datetime.now(timezone.utc).isoformat()
    bucket_name = getattr(settings, "GCS_BUCKET_NAME", "")
    case_docs = []
    for doc in uploaded_docs:
        raw_type = doc.get("document_type")
        raw_type_val = raw_type.value if isinstance(raw_type, DocumentType) else str(raw_type)
        gcs_uri = doc.get("gcs_uri") or (
            f"gs://{bucket_name}/{doc.get('gcs_path') or doc.get('blob_name') or doc.get('stored_filename', '')}"
        )
        case_docs.append(
            UploadedDocumentItem(
                doc_type=DOC_TYPE_MAP.get(raw_type_val, "medical_report"),
                filename=doc.get("original_filename") or doc.get("filename") or doc.get("stored_filename", ""),
                gcs_uri=gcs_uri,
                content_type=doc.get("content_type") or "application/octet-stream",
                uploaded_at=(doc.get("uploaded_at").isoformat() if hasattr(doc.get("uploaded_at"), "isoformat") else (str(doc.get("uploaded_at")) if doc.get("uploaded_at") else now_iso)),
            )
        )

    first_uri = case_docs[0].gcs_uri if case_docs else ""
    gcs_prefix = first_uri.rsplit("/", 1)[0] + "/" if "/" in first_uri else f"gs://{bucket_name}/{patient_id}/"

    firestore_service.create_case(
        patient_id=patient_id,
        patient_uid=user.uid,
        gcs_prefix=gcs_prefix,
        uploaded_documents=case_docs,
    )
    firestore_service.write_audit_log(
        actor_uid=user.uid,
        actor_role=user.role,
        action="CASE_UPLOADED",
        resource_id=patient_id,
        metadata={"document_count": len(case_docs)},
    )

    background_tasks.add_task(
        run_automated_case_pipeline,
        patient_id=patient_id,
        actor_uid=user.uid,
        actor_role=user.role,
    )

    return PatientBundleUploadResponse(
        message="All four documents uploaded successfully",
        patient_id=patient_id,
        count=len(uploaded_docs),
        documents=[DocumentMetadata(**doc) for doc in uploaded_docs],
    )


@router.get("/{patient_id}", response_model=DocumentListResponse)
async def list_patient_documents(
    patient_id: str,
    user: CurrentUser = Depends(require_roles("patient", "doctor", "admin")),
):
    _assert_document_access(patient_id, user)
    docs = gcs_service.list_documents(patient_id=patient_id)
    return DocumentListResponse(
        patient_id=patient_id,
        count=len(docs),
        documents=[DocumentMetadata(**doc) for doc in docs],
    )


@router.get("/{patient_id}/files/{stored_filename}")
async def download_patient_document(
    patient_id: str,
    stored_filename: str,
    user: CurrentUser = Depends(require_roles("patient", "doctor", "admin")),
):
    _assert_document_access(patient_id, user)
    content, content_type, filename = gcs_service.download_document(
        patient_id=patient_id,
        stored_filename=stored_filename,
    )
    return Response(
        content=content,
        media_type=content_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
