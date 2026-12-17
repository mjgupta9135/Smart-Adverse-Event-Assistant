from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel

CaseStatus = Literal[
    "UPLOADED",
    "PROCESSING",
    "READY_FOR_REVIEW",
    "UNDER_REVIEW",
    "FINALIZED",
]

DocType = Literal[
    "medical_report",
    "prescription_bill",
    "medicine_image",
    "audio_note",
]


class UploadedDocumentItem(BaseModel):
    doc_type: DocType
    filename: str
    gcs_uri: str
    content_type: str
    uploaded_at: Optional[str] = None
    signed_url: Optional[str] = None


class PatientDoctorSummary(BaseModel):
    """Plain-language patient-facing summary extracted only from a FINALIZED report."""
    department: Optional[str] = None
    suspected_medicine: Optional[str] = None
    reported_symptoms: List[str] = []
    reaction_likelihood: Optional[str] = None
    reaction_explanation: Optional[str] = None
    allergy_alert: Optional[str] = None
    what_to_do_next: List[str] = []
    doctor_message: Optional[str] = None
    emergency_signs: List[str] = []
    finalized_at: Optional[str] = None


class CaseStatusResponse(BaseModel):
    """Patient-facing view: status, uploaded documents, and finalized doctor guidance."""
    patient_id: str
    status: CaseStatus
    department: Optional[str] = None
    uploaded_documents: List[UploadedDocumentItem] = []
    doctor_summary: Optional[PatientDoctorSummary] = None
    created_at: str
    updated_at: str
    finalized_at: Optional[str] = None


class CaseDetailResponse(BaseModel):
    """Doctor & Admin view: uploaded documents, processed data, draft & final report."""
    patient_id: str
    patient_uid: str
    department: Optional[str] = None
    assigned_doctor_uid: Optional[str] = None
    status: CaseStatus
    gcs_prefix: str
    uploaded_documents: List[UploadedDocumentItem] = []
    processed_data: Optional[Dict[str, Any]] = None
    report_draft: Optional[Dict[str, Any]] = None
    report_final: Optional[Dict[str, Any]] = None
    last_edited_by: Optional[str] = None
    finalized_at: Optional[str] = None
    finalized_by: Optional[str] = None
    created_at: str
    updated_at: str


class ReportDraftUpdateRequest(BaseModel):
    report_draft: Dict[str, Any]


class ReportFinalizeRequest(BaseModel):
    report_final: Dict[str, Any]


class AssignCaseRequest(BaseModel):
    department: str
    assigned_doctor_uid: Optional[str] = None
