from datetime import datetime
from enum import Enum
from typing import List, Optional
from pydantic import BaseModel


class DocumentType(str, Enum):
    MEDICAL_HISTORY = "medical_history"
    PRESCRIPTION_OR_BILL = "prescription_or_bill"
    MEDICINE_PHOTO = "medicine_photo"
    AUDIO_DESCRIPTION = "audio_description"


class DocumentMetadata(BaseModel):
    patient_id: str
    document_type: str
    stored_filename: str
    original_filename: Optional[str] = None
    gcs_path: str
    gcs_uri: str
    content_type: Optional[str] = None
    size_bytes: int
    uploaded_at: Optional[datetime] = None


class PatientBundleUploadResponse(BaseModel):
    status: str = "success"
    message: str
    patient_id: str
    count: int
    documents: List[DocumentMetadata]


class DocumentListResponse(BaseModel):
    patient_id: str
    count: int
    documents: List[DocumentMetadata]