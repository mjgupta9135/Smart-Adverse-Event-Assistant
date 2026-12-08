import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Tuple

from fastapi import status
from google.api_core.exceptions import GoogleAPIError, NotFound
from google.cloud import storage

from app.config.settings import settings
from app.schemas.document import DocumentType
from app.utils.exceptions import AppException
from app.utils.logger import get_logger

logger = get_logger("gcs_service")

ALLOWED_EXTENSIONS_BY_TYPE = {
    DocumentType.MEDICAL_HISTORY: {".pdf", ".txt", ".docx", ".png", ".jpg", ".jpeg"},
    DocumentType.PRESCRIPTION_OR_BILL: {".pdf", ".png", ".jpg", ".jpeg", ".webp"},
    DocumentType.MEDICINE_PHOTO: {".png", ".jpg", ".jpeg", ".webp"},
    DocumentType.AUDIO_DESCRIPTION: {".mp3", ".wav", ".m4a", ".ogg", ".webm"},
}

STANDARD_FILENAME_LABELS = {
    DocumentType.MEDICAL_HISTORY: "medical_report",
    DocumentType.PRESCRIPTION_OR_BILL: "prescription_bill",
    DocumentType.MEDICINE_PHOTO: "medicine_image",
    DocumentType.AUDIO_DESCRIPTION: "audio",
}

MAX_FILE_SIZE_BYTES = 25 * 1024 * 1024  # 25 MB per file


class GCSService:
    def __init__(self) -> None:
        self.client = storage.Client(project=settings.GCP_PROJECT_ID)
        self.bucket_name = settings.GCS_BUCKET_NAME
        self.bucket = self.client.bucket(self.bucket_name)

    @staticmethod
    def generate_patient_id() -> str:
        """Generate a unique patient ID (e.g., PAT-A1B2C3D4)."""
        return f"PAT-{uuid.uuid4().hex[:8].upper()}"

    @staticmethod
    def _sanitize_segment(value: str) -> str:
        """Allow only safe alphanumeric, dash, underscore, and dot characters."""
        cleaned = re.sub(r"[^A-Za-z0-9._-]", "_", value.strip())
        if not cleaned or cleaned in {".", ".."}:
            raise AppException(
                message="Invalid identifier or filename provided.",
                status_code=status.HTTP_400_BAD_REQUEST,
                error_code="INVALID_NAME",
            )
        return cleaned

    def _validate_file(
        self,
        document_type: DocumentType,
        filename: str,
        content: bytes,
    ) -> Tuple[str, str]:
        """Validate extension, non-empty content, and file size before uploading."""
        safe_original_name = self._sanitize_segment(Path(filename).name)
        ext = Path(safe_original_name).suffix.lower()

        allowed_exts = ALLOWED_EXTENSIONS_BY_TYPE[document_type]
        if ext not in allowed_exts:
            raise AppException(
                message=(
                    f"Unsupported file type '{ext}' for '{document_type.value}'. "
                    f"Allowed: {', '.join(sorted(allowed_exts))}"
                ),
                status_code=status.HTTP_400_BAD_REQUEST,
                error_code="UNSUPPORTED_FILE_TYPE",
            )

        if not content:
            raise AppException(
                message=f"Uploaded file for '{document_type.value}' is empty.",
                status_code=status.HTTP_400_BAD_REQUEST,
                error_code="EMPTY_FILE",
            )

        if len(content) > MAX_FILE_SIZE_BYTES:
            raise AppException(
                message=f"File for '{document_type.value}' exceeds the 25 MB maximum size limit.",
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                error_code="FILE_TOO_LARGE",
            )

        return safe_original_name, ext

    def upload_patient_bundle(
        self,
        files_payload: Dict[DocumentType, Tuple[str, bytes, str]],
    ) -> Tuple[str, List[dict]]:
        """Validate all 4 documents first, then upload with standardized patientId filenames."""
        # 1. Validate all 4 files before touching GCS (all-or-nothing)
        validated_files = []
        for doc_type, (filename, content, content_type) in files_payload.items():
            safe_name, ext = self._validate_file(doc_type, filename, content)
            validated_files.append((doc_type, safe_name, ext, content, content_type))

        # 2. Generate unique patient_id and upload with standardized names
        patient_id = self.generate_patient_id()
        uploaded_docs: List[dict] = []

        try:
            for doc_type, safe_original_name, ext, content, content_type in validated_files:
                standard_label = STANDARD_FILENAME_LABELS[doc_type]
                stored_filename = f"{patient_id}_{standard_label}{ext}"
                gcs_path = f"documents/{patient_id}/{stored_filename}"

                blob = self.bucket.blob(gcs_path)
                blob.metadata = {
                    "patient_id": patient_id,
                    "document_type": doc_type.value,
                    "original_filename": safe_original_name,
                }
                blob.upload_from_string(
                    content,
                    content_type=content_type or "application/octet-stream",
                    if_generation_match=0,
                )

                uploaded_docs.append(
                    {
                        "patient_id": patient_id,
                        "document_type": doc_type.value,
                        "stored_filename": stored_filename,
                        "original_filename": safe_original_name,
                        "gcs_path": gcs_path,
                        "gcs_uri": f"gs://{self.bucket_name}/{gcs_path}",
                        "content_type": content_type or "application/octet-stream",
                        "size_bytes": len(content),
                        "uploaded_at": datetime.now(timezone.utc),
                    }
                )

            logger.info(
                "patient_bundle_uploaded",
                patient_id=patient_id,
                document_count=len(uploaded_docs),
            )
            return patient_id, uploaded_docs

        except GoogleAPIError as exc:
            logger.error("gcs_bundle_upload_failed", patient_id=patient_id, error=str(exc))
            raise AppException(
                message="Failed to upload documents to Google Cloud Storage.",
                status_code=status.HTTP_502_BAD_GATEWAY,
                error_code="GCS_UPLOAD_ERROR",
            )

    def list_documents(self, patient_id: str) -> List[dict]:
        safe_patient_id = self._sanitize_segment(patient_id)
        prefix = f"documents/{safe_patient_id}/"

        try:
            blobs = self.client.list_blobs(self.bucket_name, prefix=prefix)
            documents = []
            for blob in blobs:
                if blob.name.endswith("/"):
                    continue
                stored_filename = Path(blob.name).name
                metadata = blob.metadata or {}
                documents.append(
                    {
                        "patient_id": safe_patient_id,
                        "document_type": metadata.get("document_type", "unknown"),
                        "stored_filename": stored_filename,
                        "original_filename": metadata.get("original_filename", stored_filename),
                        "gcs_path": blob.name,
                        "gcs_uri": f"gs://{self.bucket_name}/{blob.name}",
                        "content_type": blob.content_type,
                        "size_bytes": blob.size or 0,
                        "uploaded_at": blob.time_created,
                    }
                )

            logger.info("documents_listed", patient_id=safe_patient_id, count=len(documents))
            return documents

        except GoogleAPIError as exc:
            logger.error("gcs_list_failed", patient_id=safe_patient_id, error=str(exc))
            raise AppException(
                message="Failed to list documents from Google Cloud Storage.",
                status_code=status.HTTP_502_BAD_GATEWAY,
                error_code="GCS_LIST_ERROR",
            )

    def download_document(self, patient_id: str, stored_filename: str) -> Tuple[bytes, str, str]:
        safe_patient_id = self._sanitize_segment(patient_id)
        safe_filename = self._sanitize_segment(stored_filename)
        gcs_path = f"documents/{safe_patient_id}/{safe_filename}"

        try:
            blob = self.bucket.blob(gcs_path)
            if not blob.exists():
                raise AppException(
                    message=f"Document '{safe_filename}' not found for patient '{safe_patient_id}'.",
                    status_code=status.HTTP_404_NOT_FOUND,
                    error_code="DOCUMENT_NOT_FOUND",
                )

            blob.reload()
            content = blob.download_as_bytes()
            content_type = blob.content_type or "application/octet-stream"

            logger.info(
                "document_downloaded",
                patient_id=safe_patient_id,
                gcs_path=gcs_path,
                size_bytes=len(content),
            )
            return content, content_type, safe_filename

        except AppException:
            raise
        except NotFound:
            raise AppException(
                message=f"Document '{safe_filename}' not found for patient '{safe_patient_id}'.",
                status_code=status.HTTP_404_NOT_FOUND,
                error_code="DOCUMENT_NOT_FOUND",
            )
        except GoogleAPIError as exc:
            logger.error("gcs_download_failed", patient_id=safe_patient_id, error=str(exc))
            raise AppException(
                message="Failed to download document from Google Cloud Storage.",
                status_code=status.HTTP_502_BAD_GATEWAY,
                error_code="GCS_DOWNLOAD_ERROR",
            )
    def save_extraction_artifact(self, patient_id: str, artifact_name: str, json_content: str) -> str:
        """Save extracted JSON for a step under extracted-data/{patient_id}/{artifact_name}.json."""
        safe_patient_id = self._sanitize_segment(patient_id)
        safe_artifact = self._sanitize_segment(artifact_name)
        gcs_path = f"extracted-data/{safe_patient_id}/{safe_artifact}.json"

        try:
            blob = self.bucket.blob(gcs_path)
            blob.metadata = {
                "patient_id": safe_patient_id,
                "artifact_name": safe_artifact,
            }
            blob.upload_from_string(
                json_content,
                content_type="application/json",
            )
            gcs_uri = f"gs://{self.bucket_name}/{gcs_path}"
            logger.info(
                "extraction_artifact_saved",
                patient_id=safe_patient_id,
                artifact_name=safe_artifact,
                gcs_uri=gcs_uri,
            )
            return gcs_uri
        except GoogleAPIError as exc:
            logger.error("gcs_save_artifact_failed", patient_id=safe_patient_id, error=str(exc))
            raise AppException(
                message="Failed to save extraction artifact to Google Cloud Storage.",
                status_code=status.HTTP_502_BAD_GATEWAY,
                error_code="GCS_SAVE_EXTRACTION_ERROR",
            )

    def get_extraction_artifact(self, patient_id: str, artifact_name: str) -> str:
        """Fetch previously saved extraction JSON artifact from GCS."""
        safe_patient_id = self._sanitize_segment(patient_id)
        safe_artifact = self._sanitize_segment(artifact_name)
        gcs_path = f"extracted-data/{safe_patient_id}/{safe_artifact}.json"

        try:
            blob = self.bucket.blob(gcs_path)
            if not blob.exists():
                raise AppException(
                    message=f"No '{safe_artifact}' extraction found for patient '{safe_patient_id}'.",
                    status_code=status.HTTP_404_NOT_FOUND,
                    error_code="EXTRACTION_NOT_FOUND",
                )
            return blob.download_as_text(encoding="utf-8")
        except AppException:
            raise
        except GoogleAPIError as exc:
            logger.error("gcs_get_artifact_failed", patient_id=safe_patient_id, error=str(exc))
            raise AppException(
                message="Failed to retrieve extraction artifact from Google Cloud Storage.",
                status_code=status.HTTP_502_BAD_GATEWAY,
                error_code="GCS_GET_EXTRACTION_ERROR",
            )


gcs_service = GCSService()