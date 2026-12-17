import io
import re
import zipfile
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Tuple, Type

from fastapi import status
from google import genai
from google.genai import types
from google.genai.errors import APIError
from pydantic import BaseModel
from pypdf import PdfReader

from app.config.settings import settings
from app.schemas.extraction import (
    AudioDescriptionExtraction,
    AudioDescriptionExtractionResponse,
    MedicalHistoryExtraction,
    MedicalHistoryExtractionResponse,
    MedicinePhotoExtraction,
    MedicinePhotoExtractionResponse,
    PrescriptionBillExtraction,
    PrescriptionBillExtractionResponse,
    SourceDocumentRef,
    VerificationReport,
)
from app.services.gcs_service import gcs_service
from app.utils.exceptions import AppException
from app.utils.logger import get_logger

logger = get_logger("gemini_service")

NORMALIZED_MIME_TYPES = {
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".txt": "text/plain",
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".m4a": "audio/mp4",
    ".ogg": "audio/ogg",
    ".flac": "audio/flac",
    ".webm": "audio/webm",
    ".aac": "audio/aac",
}

MEDICAL_HISTORY_SYSTEM_INSTRUCTION = """You are a clinical pharmacovigilance data extraction specialist.
Extract structured clinical baseline details from the patient's Medical History & Diagnostic Report.

Strict Anti-Hallucination Rules:
1. Extract ONLY facts explicitly stated in the report. Never guess, infer, or fabricate clinical values.
2. Include patient age, sex, weight, chronic comorbidities, known drug/food allergies (with reaction details), concomitant medications, and all abnormal/HIGH/LOW laboratory findings.
3. Include short exact contiguous verbatim quotes copied directly from the PDF under evidence_quotes supporting allergies and key clinical conditions.
4. If any field is missing or illegible, return null (or an empty list) and add a note in extraction_warnings.
"""

PRESCRIPTION_BILL_SYSTEM_INSTRUCTION = """You are a clinical pharmacovigilance data extraction specialist.
Extract structured medication, dosage, diagnosis, prescriber, and pharmacy invoice details from all pages of the patient's Prescription and/or Pharmacy Bill.

Strict Anti-Hallucination Rules:
1. Extract ONLY facts explicitly printed in the prescription or tax invoice. Never guess or fabricate batch numbers, invoice numbers, dates, or dosages.
2. Combine details across pages when Page 1 is a doctor's prescription and Page 2 is a pharmacy bill (e.g., match the prescribed drug with its batch number and expiry date on the bill).
3. For evidence_quotes, copy ONLY exact contiguous phrases as printed on a single line or single table cell (never combine a table column header with a separate row's value).
4. If any field is missing or illegible, return null (or an empty list) and add a note in extraction_warnings.
"""

MEDICINE_PHOTO_SYSTEM_INSTRUCTION = """You are a pharmacovigilance packaging inspection specialist.
Extract structured drug identification details from the photograph of the medicine box, blister strip, or bottle label.

Strict Anti-Hallucination Rules:
1. Read ONLY text visibly printed on the packaging in the image. Never infer active ingredients, batch numbers, dates, or manufacturer names from memory if not printed.
2. Extract brand_name, generic_composition (with exact strengths), dosage_form, batch_number, manufacturing_date, expiry_date, manufacturer_name, and mrp_or_price.
3. Set packaging_readability strictly to CLEAR, PARTIALLY_BLURRY, or GLARE_OR_CROPPED.
4. If any field is missing, blurry, folded, or cropped out, return null for that field and list its field name in unreadable_fields.
5. Copy exact visible printed snippets into visible_text_quotes.
"""

AUDIO_DESCRIPTION_SYSTEM_INSTRUCTION = """You are a clinical pharmacovigilance medical transcription and adverse event extraction specialist.
Listen carefully to the patient's voice recording and perform a strict two-step extraction.

Strict Anti-Hallucination Rules:
1. First, transcribe the spoken audio word-for-word in its original language under verbatim_transcript.
2. Second, provide a literal, faithful English translation under english_translation without adding clinical diagnoses or assumptions not spoken by the patient.
3. Extract suspected_drug_mentioned, dose_count_before_onset, symptom_onset_timing, reported_symptoms, severity_indicators, action_taken_with_drug, and outcome_or_recovery_status strictly from what was spoken.
4. Set audio_quality strictly to CLEAR, BACKGROUND_NOISE, or PARTIALLY_INAUDIBLE.
5. Under evidence_quotes, copy 2-4 exact verbatim substrings directly from english_translation (or verbatim_transcript) supporting the drug mentioned, symptoms, and action taken.
6. If any detail is not spoken in the audio, return null (or an empty list) and never fabricate information.
7. CRITICAL ANTI-HALLUCINATION RULE: If the audio contains NO intelligible human speech (e.g., silence, static, background noise, or a pure tone/beep), set audio_quality to PARTIALLY_INAUDIBLE, set verbatim_transcript and english_translation to empty strings, return null/empty lists for all clinical fields and evidence_quotes, and NEVER invent a patient story, drug name, or symptom.
"""


class GeminiExtractionService:
    def __init__(self) -> None:
        self.client = genai.Client(
            vertexai=True,
            project=settings.GCP_PROJECT_ID,
            location=settings.GEMINI_LOCATION,
            http_options=types.HttpOptions(timeout=120_000),
        )
        self.model = settings.GEMINI_MODEL

    @staticmethod
    def _normalize_text(text: str) -> str:
        """Collapse whitespace and lowercase text for deterministic substring checks."""
        return re.sub(r"\s+", " ", text).strip().lower()

    @staticmethod
    def _dedupe_items(items: List[str]) -> List[str]:
        """Deduplicate candidate strings while preserving order."""
        seen = set()
        unique_items: List[str] = []
        for item in items:
            if not item or not item.strip():
                continue
            key = item.strip().lower()
            if key not in seen:
                seen.add(key)
                unique_items.append(item.strip())
        return unique_items

    @staticmethod
    def _extract_docx_text(docx_bytes: bytes) -> str:
        with zipfile.ZipFile(io.BytesIO(docx_bytes)) as zf:
            xml_content = zf.read("word/document.xml")
        tree = ET.fromstring(xml_content)
        paragraphs = []
        for elem in tree.iter():
            if elem.tag.endswith("}p"):
                texts = [t.text for t in elem.iter() if t.tag.endswith("}t") and t.text]
                if texts:
                    paragraphs.append("".join(texts))
        return "\n".join(paragraphs)

    def _find_patient_document(self, patient_id: str, target_doc_type: str, filename_suffix: str) -> dict:
        """Locate the specific document for a patient inside the configured GCS bucket."""
        docs = gcs_service.list_documents(patient_id=patient_id)
        if not docs:
            raise AppException(
                message=f"No uploaded documents found in GCS for patient '{patient_id}'.",
                status_code=status.HTTP_404_NOT_FOUND,
                error_code="PATIENT_DOCUMENTS_NOT_FOUND",
            )

        for doc in docs:
            if doc.get("document_type") == target_doc_type:
                return doc
            if Path(doc["stored_filename"]).stem.lower().endswith(filename_suffix):
                return doc

        raise AppException(
            message=f"Document '{target_doc_type}' not found for patient '{patient_id}'.",
            status_code=status.HTTP_404_NOT_FOUND,
            error_code="REQUIRED_DOCUMENT_MISSING",
        )

    def _build_gemini_part(self, patient_id: str, doc: dict) -> Tuple[types.Part, str]:
        """Build a Vertex AI Gemini Part from GCS URI (or extracted text for .txt/.docx)."""
        stored_filename = doc["stored_filename"]
        gcs_uri = doc["gcs_uri"]
        ext = Path(stored_filename).suffix.lower()

        if ext == ".docx":
            raw_bytes, _, _ = gcs_service.download_document(patient_id, stored_filename)
            return types.Part.from_text(text=self._extract_docx_text(raw_bytes)), "text/plain"

        if ext == ".txt":
            raw_bytes, _, _ = gcs_service.download_document(patient_id, stored_filename)
            return types.Part.from_text(text=raw_bytes.decode("utf-8", errors="replace")), "text/plain"

        mime_type = NORMALIZED_MIME_TYPES.get(ext)
        if not mime_type:
            raise AppException(
                message=f"Unsupported file extension '{ext}' for extraction.",
                status_code=status.HTTP_400_BAD_REQUEST,
                error_code="UNSUPPORTED_EXTRACTION_MEDIA",
            )

        return types.Part.from_uri(file_uri=gcs_uri, mime_type=mime_type), mime_type

    def _verify_pdf_grounding(
        self,
        patient_id: str,
        doc: dict,
        candidate_strings: List[str],
    ) -> VerificationReport:
        """Deterministically verify Gemini-extracted strings against raw PDF text using pypdf."""
        stored_filename = doc["stored_filename"]
        ext = Path(stored_filename).suffix.lower()

        if ext != ".pdf":
            return VerificationReport(
                grounding_method="non_pdf_image_or_text",
                verified_items=[],
                unverified_items=[],
                confidence_status="NEEDS_REVIEW",
            )

        raw_bytes, _, _ = gcs_service.download_document(patient_id, stored_filename)
        reader = PdfReader(io.BytesIO(raw_bytes))
        raw_pdf_text = "\n".join(page.extract_text() or "" for page in reader.pages)
        normalized_pdf = self._normalize_text(raw_pdf_text)

        if not normalized_pdf:
            return VerificationReport(
                grounding_method="scanned_pdf_no_text_layer",
                verified_items=[],
                unverified_items=[],
                confidence_status="SCANNED_NO_TEXT_LAYER",
            )

        verified: List[str] = []
        unverified: List[str] = []

        for item in self._dedupe_items(candidate_strings):
            norm_item = self._normalize_text(item)
            if norm_item in normalized_pdf:
                verified.append(item)
            else:
                unverified.append(item)

        confidence = "VERIFIED" if (verified and not unverified) else "NEEDS_REVIEW"

        logger.info(
            "pdf_grounding_verification_completed",
            patient_id=patient_id,
            stored_filename=stored_filename,
            verified_count=len(verified),
            unverified_count=len(unverified),
            confidence_status=confidence,
        )

        return VerificationReport(
            grounding_method="pypdf_exact_text_match",
            verified_items=verified,
            unverified_items=unverified,
            confidence_status=confidence,
        )

    @staticmethod
    def _verify_medicine_photo_guardrails(parsed_data: MedicinePhotoExtraction) -> VerificationReport:
        """Deterministic completeness and readability check prior to cross-document triangulation."""
        critical_fields = {
            "brand_name": parsed_data.brand_name,
            "batch_number": parsed_data.batch_number,
            "expiry_date": parsed_data.expiry_date,
        }
        verified = [f"{k}: {v}" for k, v in critical_fields.items() if v]
        unverified = [f"missing_{k}" for k, v in critical_fields.items() if not v]

        if parsed_data.packaging_readability != "CLEAR":
            unverified.append(f"readability={parsed_data.packaging_readability}")
        unverified.extend(parsed_data.unreadable_fields)

        confidence = "READY_FOR_TRIANGULATION" if (verified and not unverified) else "NEEDS_REVIEW"
        return VerificationReport(
            grounding_method="visual_readability_and_field_check",
            verified_items=verified,
            unverified_items=unverified,
            confidence_status=confidence,
        )

    def _verify_audio_guardrails(self, parsed_data: AudioDescriptionExtraction) -> VerificationReport:
        """Deterministically verify audio evidence quotes against the dual-pass transcript/translation."""
        norm_verbatim = self._normalize_text(parsed_data.verbatim_transcript)
        norm_english = self._normalize_text(parsed_data.english_translation)

        verified: List[str] = []
        unverified: List[str] = []

        if not norm_verbatim:
            unverified.append("missing_verbatim_transcript")
        if not norm_english:
            unverified.append("missing_english_translation")
        if parsed_data.audio_quality != "CLEAR":
            unverified.append(f"audio_quality={parsed_data.audio_quality}")
        if not parsed_data.reported_symptoms:
            unverified.append("no_reported_symptoms_extracted")

        for quote in self._dedupe_items(parsed_data.evidence_quotes):
            norm_quote = self._normalize_text(quote)
            if norm_quote in norm_verbatim or norm_quote in norm_english:
                verified.append(quote)
            else:
                unverified.append(quote)

        confidence = "READY_FOR_TRIANGULATION" if (verified and not unverified) else "NEEDS_REVIEW"
        return VerificationReport(
            grounding_method="transcript_quote_grounding_check",
            verified_items=verified,
            unverified_items=unverified,
            confidence_status=confidence,
        )

    def _run_structured_extraction(
        self,
        patient_id: str,
        doc: dict,
        doc_type: str,
        system_instruction: str,
        user_prompt: str,
        schema_cls: Type[BaseModel],
    ) -> Tuple[BaseModel, SourceDocumentRef]:
        part, used_mime = self._build_gemini_part(patient_id, doc)

        logger.info(
            f"gemini_{doc_type}_started",
            patient_id=patient_id,
            model=self.model,
            gcs_uri=doc["gcs_uri"],
            mime_type=used_mime,
        )

        try:
            response = self.client.models.generate_content(
                model=self.model,
                contents=[part, user_prompt],
                config=types.GenerateContentConfig(
                    system_instruction=system_instruction,
                    response_mime_type="application/json",
                    response_schema=schema_cls,
                    temperature=0.0,
                ),
            )

            if not response.text:
                raise AppException(
                    message=f"Gemini returned an empty response for '{doc_type}'.",
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    error_code="EMPTY_GEMINI_RESPONSE",
                )

            parsed_data = schema_cls.model_validate_json(response.text)
            source_ref = SourceDocumentRef(
                document_type=doc_type,
                stored_filename=doc["stored_filename"],
                gcs_uri=doc["gcs_uri"],
                mime_type_used=used_mime,
            )
            return parsed_data, source_ref

        except AppException:
            raise
        except APIError as exc:
            logger.error(f"gemini_{doc_type}_api_error", patient_id=patient_id, error=str(exc))
            raise AppException(
                message=f"Vertex AI Gemini failed on '{doc_type}': {exc.message}",
                status_code=status.HTTP_502_BAD_GATEWAY,
                error_code="VERTEX_GEMINI_ERROR",
            )
        except Exception as exc:
            logger.error(f"gemini_{doc_type}_parse_error", patient_id=patient_id, error=str(exc))
            raise AppException(
                message=f"Failed to parse structured extraction from '{doc_type}'.",
                status_code=status.HTTP_502_BAD_GATEWAY,
                error_code="EXTRACTION_PARSE_ERROR",
            )

    def extract_medical_history(self, patient_id: str) -> MedicalHistoryExtractionResponse:
        doc = self._find_patient_document(
            patient_id=patient_id,
            target_doc_type="medical_history",
            filename_suffix="_medical_report",
        )
        parsed_data, source_ref = self._run_structured_extraction(
            patient_id=patient_id,
            doc=doc,
            doc_type="medical_history",
            system_instruction=MEDICAL_HISTORY_SYSTEM_INSTRUCTION,
            user_prompt="Extract all structured clinical history, allergies, concomitant medications, and abnormal lab results from this medical report.",
            schema_cls=MedicalHistoryExtraction,
        )

        candidates = list(parsed_data.evidence_quotes) + [
            lab.value for lab in parsed_data.abnormal_labs if lab.value
        ]
        verification = self._verify_pdf_grounding(patient_id, doc, candidates)

        result = MedicalHistoryExtractionResponse(
            patient_id=patient_id,
            model_used=self.model,
            extracted_at=datetime.now(timezone.utc),
            requires_human_review=True,
            extracted_gcs_uri=f"gs://{settings.GCS_BUCKET_NAME}/extracted-data/{patient_id}/medical_history.json",
            source_document=source_ref,
            verification_report=verification,
            extracted_data=parsed_data,
        )
        result.extracted_gcs_uri = gcs_service.save_extraction_artifact(
            patient_id=patient_id,
            artifact_name="medical_history",
            json_content=result.model_dump_json(indent=2),
        )
        logger.info("gemini_medical_history_completed", patient_id=patient_id)
        return result

    def get_saved_medical_history(self, patient_id: str) -> MedicalHistoryExtractionResponse:
        raw_json = gcs_service.get_extraction_artifact(patient_id=patient_id, artifact_name="medical_history")
        return MedicalHistoryExtractionResponse.model_validate_json(raw_json)

    def extract_prescription_bill(self, patient_id: str) -> PrescriptionBillExtractionResponse:
        doc = self._find_patient_document(
            patient_id=patient_id,
            target_doc_type="prescription_or_bill",
            filename_suffix="_prescription_bill",
        )
        parsed_data, source_ref = self._run_structured_extraction(
            patient_id=patient_id,
            doc=doc,
            doc_type="prescription_or_bill",
            system_instruction=PRESCRIPTION_BILL_SYSTEM_INSTRUCTION,
            user_prompt="Extract all prescribed medicines, primary suspected drug, dosage, frequency, duration, diagnosis, prescriber, invoice number, batch number, and expiry date from this prescription and pharmacy bill.",
            schema_cls=PrescriptionBillExtraction,
        )

        candidates = list(parsed_data.evidence_quotes) + [
            val
            for val in [
                parsed_data.suspected_drug_prescribed,
                parsed_data.pharmacy_invoice_number,
                parsed_data.batch_number_on_bill,
                parsed_data.expiry_date_on_bill,
            ]
            if val
        ]
        verification = self._verify_pdf_grounding(patient_id, doc, candidates)

        result = PrescriptionBillExtractionResponse(
            patient_id=patient_id,
            model_used=self.model,
            extracted_at=datetime.now(timezone.utc),
            requires_human_review=True,
            extracted_gcs_uri=f"gs://{settings.GCS_BUCKET_NAME}/extracted-data/{patient_id}/prescription_or_bill.json",
            source_document=source_ref,
            verification_report=verification,
            extracted_data=parsed_data,
        )
        result.extracted_gcs_uri = gcs_service.save_extraction_artifact(
            patient_id=patient_id,
            artifact_name="prescription_or_bill",
            json_content=result.model_dump_json(indent=2),
        )
        logger.info("gemini_prescription_bill_completed", patient_id=patient_id)
        return result

    def get_saved_prescription_bill(self, patient_id: str) -> PrescriptionBillExtractionResponse:
        raw_json = gcs_service.get_extraction_artifact(patient_id=patient_id, artifact_name="prescription_or_bill")
        return PrescriptionBillExtractionResponse.model_validate_json(raw_json)

    def extract_medicine_photo(self, patient_id: str) -> MedicinePhotoExtractionResponse:
        doc = self._find_patient_document(
            patient_id=patient_id,
            target_doc_type="medicine_photo",
            filename_suffix="_medicine_image",
        )
        parsed_data, source_ref = self._run_structured_extraction(
            patient_id=patient_id,
            doc=doc,
            doc_type="medicine_photo",
            system_instruction=MEDICINE_PHOTO_SYSTEM_INSTRUCTION,
            user_prompt="Inspect this medicine packaging photo and extract the exact printed brand name, active composition, dosage form, batch number, manufacturing date, expiry date, manufacturer, MRP, readability status, and verbatim visible text snippets.",
            schema_cls=MedicinePhotoExtraction,
        )

        verification = self._verify_medicine_photo_guardrails(parsed_data)

        result = MedicinePhotoExtractionResponse(
            patient_id=patient_id,
            model_used=self.model,
            extracted_at=datetime.now(timezone.utc),
            requires_human_review=True,
            extracted_gcs_uri=f"gs://{settings.GCS_BUCKET_NAME}/extracted-data/{patient_id}/medicine_photo.json",
            source_document=source_ref,
            verification_report=verification,
            extracted_data=parsed_data,
        )
        result.extracted_gcs_uri = gcs_service.save_extraction_artifact(
            patient_id=patient_id,
            artifact_name="medicine_photo",
            json_content=result.model_dump_json(indent=2),
        )
        logger.info("gemini_medicine_photo_completed", patient_id=patient_id)
        return result

    def get_saved_medicine_photo(self, patient_id: str) -> MedicinePhotoExtractionResponse:
        raw_json = gcs_service.get_extraction_artifact(patient_id=patient_id, artifact_name="medicine_photo")
        return MedicinePhotoExtractionResponse.model_validate_json(raw_json)

    def extract_audio_description(self, patient_id: str) -> AudioDescriptionExtractionResponse:
        doc = self._find_patient_document(
            patient_id=patient_id,
            target_doc_type="audio_description",
            filename_suffix="_audio",
        )
        parsed_data, source_ref = self._run_structured_extraction(
            patient_id=patient_id,
            doc=doc,
            doc_type="audio_description",
            system_instruction=AUDIO_DESCRIPTION_SYSTEM_INSTRUCTION,
            user_prompt="Transcribe this patient voice recording verbatim in its original language, translate it faithfully into English, and extract the suspected drug mentioned, dose count before onset, onset timing, reported adverse symptoms, severity indicators, action taken with the drug, and outcome. If there is no intelligible human speech (only silence, noise, or tones), do NOT hallucinate—leave transcript, translation, and clinical fields empty/null.",
            schema_cls=AudioDescriptionExtraction,
        )

        verification = self._verify_audio_guardrails(parsed_data)

        result = AudioDescriptionExtractionResponse(
            patient_id=patient_id,
            model_used=self.model,
            extracted_at=datetime.now(timezone.utc),
            requires_human_review=True,
            extracted_gcs_uri=f"gs://{settings.GCS_BUCKET_NAME}/extracted-data/{patient_id}/audio_description.json",
            source_document=source_ref,
            verification_report=verification,
            extracted_data=parsed_data,
        )
        result.extracted_gcs_uri = gcs_service.save_extraction_artifact(
            patient_id=patient_id,
            artifact_name="audio_description",
            json_content=result.model_dump_json(indent=2),
        )
        logger.info("gemini_audio_description_completed", patient_id=patient_id)
        return result

    def get_saved_audio_description(self, patient_id: str) -> AudioDescriptionExtractionResponse:
        raw_json = gcs_service.get_extraction_artifact(patient_id=patient_id, artifact_name="audio_description")
        return AudioDescriptionExtractionResponse.model_validate_json(raw_json)


gemini_extraction_service = GeminiExtractionService()
