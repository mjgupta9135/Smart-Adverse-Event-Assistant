from datetime import datetime
from typing import List, Optional
from pydantic import BaseModel, Field


class VerificationReport(BaseModel):
    grounding_method: str = Field(..., description="Verification method used (e.g., pypdf_exact_text_match)")
    verified_items: List[str] = Field(default_factory=list, description="Extracted values/quotes confirmed against source checks")
    unverified_items: List[str] = Field(default_factory=list, description="Extracted values/quotes needing manual or cross-document verification")
    confidence_status: str = Field(..., description="VERIFIED, READY_FOR_TRIANGULATION, NEEDS_REVIEW, or SCANNED_NO_TEXT_LAYER")


class LabFinding(BaseModel):
    test_name: str = Field(..., description="Name of the laboratory investigation")
    value: str = Field(..., description="Observed numeric or text result")
    unit: Optional[str] = Field(None, description="Unit of measurement")
    reference_range: Optional[str] = Field(None, description="Normal biological reference interval")
    flag: Optional[str] = Field(None, description="Flag status such as HIGH, LOW, or Normal")


class MedicalHistoryExtraction(BaseModel):
    patient_age: Optional[str] = Field(None, description="Patient age if mentioned")
    patient_sex: Optional[str] = Field(None, description="Patient sex if mentioned")
    weight_kg: Optional[str] = Field(None, description="Patient weight in kg if mentioned")
    comorbidities: List[str] = Field(default_factory=list, description="Chronic medical conditions")
    known_allergies: List[str] = Field(default_factory=list, description="Known drug or food allergies with reaction details")
    concomitant_medications: List[str] = Field(default_factory=list, description="Ongoing regular medications")
    abnormal_labs: List[LabFinding] = Field(default_factory=list, description="Abnormal or flagged laboratory test findings")
    evidence_quotes: List[str] = Field(default_factory=list, description="Short verbatim quotes from the report supporting key clinical findings")
    extraction_warnings: List[str] = Field(default_factory=list, description="Notes about any missing, illegible, or unclear sections")


class PrescriptionBillExtraction(BaseModel):
    prescribed_drugs: List[str] = Field(default_factory=list, description="All medicines listed on the prescription or bill")
    suspected_drug_prescribed: Optional[str] = Field(None, description="Primary antibiotic or suspected medication name")
    dosage_and_frequency: Optional[str] = Field(None, description="Dose and frequency (e.g., 1 Tablet BD)")
    duration: Optional[str] = Field(None, description="Prescribed treatment duration (e.g., 5 Days)")
    indication_or_diagnosis: Optional[str] = Field(None, description="Provisional diagnosis or clinical indication")
    prescription_date: Optional[str] = Field(None, description="Date of prescription or pharmacy invoice")
    prescriber_name: Optional[str] = Field(None, description="Doctor or clinic name if visible")
    pharmacy_invoice_number: Optional[str] = Field(None, description="Pharmacy invoice or bill number if visible")
    batch_number_on_bill: Optional[str] = Field(None, description="Batch number of the primary suspected drug on the bill")
    expiry_date_on_bill: Optional[str] = Field(None, description="Expiry date of the primary suspected drug on the bill")
    evidence_quotes: List[str] = Field(default_factory=list, description="Short verbatim contiguous phrases copied directly from the PDF")
    extraction_warnings: List[str] = Field(default_factory=list, description="Notes about any missing, illegible, or conflicting fields")


class MedicinePhotoExtraction(BaseModel):
    brand_name: Optional[str] = Field(None, description="Printed brand/trade name on the medicine strip or box")
    generic_composition: List[str] = Field(default_factory=list, description="Active pharmaceutical ingredients and strengths printed on the label")
    dosage_form: Optional[str] = Field(None, description="Formulation such as Tablets, Capsules, Syrup, or Injection")
    batch_number: Optional[str] = Field(None, description="Printed Batch No. or Lot No.")
    manufacturing_date: Optional[str] = Field(None, description="Printed Mfg. Date if visible")
    expiry_date: Optional[str] = Field(None, description="Printed Exp. Date if visible")
    manufacturer_name: Optional[str] = Field(None, description="Manufacturer or marketed-by company name if visible")
    mrp_or_price: Optional[str] = Field(None, description="Printed MRP or retail price if visible")
    packaging_readability: str = Field(..., description="One of: CLEAR, PARTIALLY_BLURRY, GLARE_OR_CROPPED")
    unreadable_fields: List[str] = Field(default_factory=list, description="Fields that are obscured, blurry, cropped, or not present on the packaging")
    visible_text_quotes: List[str] = Field(default_factory=list, description="Exact short verbatim text snippets read directly from the packaging")
    extraction_warnings: List[str] = Field(default_factory=list, description="Notes about glare, blur, partial cropping, or missing regulatory info")


class AudioDescriptionExtraction(BaseModel):
    detected_language: str = Field(..., description="Primary spoken language in the recording (e.g., Hindi, English, Hinglish)")
    audio_quality: str = Field(..., description="One of: CLEAR, BACKGROUND_NOISE, PARTIALLY_INAUDIBLE")
    verbatim_transcript: str = Field(..., description="Exact word-for-word transcript in the original spoken language")
    english_translation: str = Field(..., description="Faithful English translation of the verbatim transcript without adding assumptions")
    suspected_drug_mentioned: Optional[str] = Field(None, description="Medicine name mentioned by the patient, if spoken")
    dose_count_before_onset: Optional[str] = Field(None, description="Number of doses taken before symptoms began, if stated")
    symptom_onset_timing: Optional[str] = Field(None, description="Time elapsed between taking the drug and symptom onset, if stated")
    reported_symptoms: List[str] = Field(default_factory=list, description="Adverse symptoms explicitly described by the patient")
    severity_indicators: List[str] = Field(default_factory=list, description="Phrases describing spread, intensity, or functional impact of symptoms")
    action_taken_with_drug: Optional[str] = Field(None, description="Whether the patient stopped, reduced, or continued the suspected medicine")
    outcome_or_recovery_status: Optional[str] = Field(None, description="Current symptom status or recovery details if mentioned")
    evidence_quotes: List[str] = Field(default_factory=list, description="Exact short verbatim substrings copied directly from verbatim_transcript or english_translation")
    extraction_warnings: List[str] = Field(default_factory=list, description="Notes on unclear words, background noise, or missing clinical timeline details")


class SourceDocumentRef(BaseModel):
    document_type: str
    stored_filename: str
    gcs_uri: str
    mime_type_used: str


class MedicalHistoryExtractionResponse(BaseModel):
    status: str = "success"
    step: str = "1/4 - medical_history"
    patient_id: str
    model_used: str
    extracted_at: datetime
    requires_human_review: bool = True
    extracted_gcs_uri: str
    source_document: SourceDocumentRef
    verification_report: Optional[VerificationReport] = None
    extracted_data: MedicalHistoryExtraction


class PrescriptionBillExtractionResponse(BaseModel):
    status: str = "success"
    step: str = "2/4 - prescription_or_bill"
    patient_id: str
    model_used: str
    extracted_at: datetime
    requires_human_review: bool = True
    extracted_gcs_uri: str
    source_document: SourceDocumentRef
    verification_report: Optional[VerificationReport] = None
    extracted_data: PrescriptionBillExtraction


class MedicinePhotoExtractionResponse(BaseModel):
    status: str = "success"
    step: str = "3/4 - medicine_photo"
    patient_id: str
    model_used: str
    extracted_at: datetime
    requires_human_review: bool = True
    extracted_gcs_uri: str
    source_document: SourceDocumentRef
    verification_report: Optional[VerificationReport] = None
    extracted_data: MedicinePhotoExtraction


class AudioDescriptionExtractionResponse(BaseModel):
    status: str = "success"
    step: str = "4/4 - audio_description"
    patient_id: str
    model_used: str
    extracted_at: datetime
    requires_human_review: bool = True
    extracted_gcs_uri: str
    source_document: SourceDocumentRef
    verification_report: Optional[VerificationReport] = None
    extracted_data: AudioDescriptionExtraction


class TriangulationCheck(BaseModel):
    check_name: str = Field(..., description="Cross-document consistency check identifier")
    status: str = Field(..., description="MATCHED, MISMATCH, PARTIAL_MATCH, or INCOMPLETE")
    sources_compared: List[str] = Field(default_factory=list)
    observed_values: dict = Field(default_factory=dict)
    details: str


class ClinicalSafetyFlag(BaseModel):
    severity: str = Field(..., description="CRITICAL, HIGH, or MODERATE")
    flag_code: str
    title: str
    evidence: List[str] = Field(default_factory=list)
    clinical_rationale: str


class ConsolidatedCaseSummary(BaseModel):
    patient_age: Optional[str] = None
    patient_sex: Optional[str] = None
    weight_kg: Optional[str] = None
    suspected_drug_brand: Optional[str] = None
    active_ingredients: List[str] = Field(default_factory=list)
    batch_number: Optional[str] = None
    expiry_date: Optional[str] = None
    dosage_and_duration: Optional[str] = None
    indication: Optional[str] = None
    reported_adverse_events: List[str] = Field(default_factory=list)
    onset_timing: Optional[str] = None
    dechallenge_action: Optional[str] = None
    known_allergies: List[str] = Field(default_factory=list)
    concomitant_medications: List[str] = Field(default_factory=list)


class TriangulatedCaseResponse(BaseModel):
    status: str = "success"
    step: str = "5/5 - cross_document_triangulation"
    patient_id: str
    triangulated_at: datetime
    overall_verification_status: str = Field(..., description="VERIFIED_WITH_CRITICAL_FLAGS, VERIFIED, or NEEDS_REVIEW")
    requires_human_review: bool = True
    extracted_gcs_uri: str
    document_verification_statuses: dict
    triangulation_checks: List[TriangulationCheck] = Field(default_factory=list)
    clinical_safety_flags: List[ClinicalSafetyFlag] = Field(default_factory=list)
    consolidated_summary: ConsolidatedCaseSummary
    source_artifacts: dict
