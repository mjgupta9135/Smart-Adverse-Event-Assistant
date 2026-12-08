import re
from datetime import datetime, timezone
from typing import Dict, List, Optional

from app.config.settings import settings
from app.schemas.extraction import (
    AudioDescriptionExtractionResponse,
    ClinicalSafetyFlag,
    ConsolidatedCaseSummary,
    MedicalHistoryExtractionResponse,
    MedicinePhotoExtractionResponse,
    PrescriptionBillExtractionResponse,
    TriangulatedCaseResponse,
    TriangulationCheck,
)
from app.services.gcs_service import gcs_service
from app.services.gemini_service import gemini_extraction_service
from app.utils.logger import get_logger

logger = get_logger("triangulation_service")

DRUG_CLASS_CONTRAINDICATIONS = [
    {
        "class_name": "Penicillin / Beta-Lactam",
        "allergy_keywords": ["penicillin", "beta-lactam", "beta lactam", "ampicillin", "amoxicillin"],
        "drug_keywords": ["amoxicillin", "amoxyclav", "augmentin", "ampicillin", "penicillin", "piperacillin", "cloxacillin"],
    },
    {
        "class_name": "Sulfonamide",
        "allergy_keywords": ["sulfa", "sulfonamide", "sulfamethoxazole", "cotrimoxazole"],
        "drug_keywords": ["sulfamethoxazole", "sulfasalazine", "sulfadiazine", "cotrimoxazole"],
    },
    {
        "class_name": "NSAID / Aspirin",
        "allergy_keywords": ["nsaid", "aspirin", "ibuprofen", "diclofenac", "naproxen"],
        "drug_keywords": ["aspirin", "ibuprofen", "diclofenac", "naproxen", "aceclofenac", "ketorolac"],
    },
]


class TriangulationService:
    @staticmethod
    def _normalize_drug_name(name: Optional[str]) -> str:
        if not name:
            return ""
        cleaned = re.sub(r"^(tab\.?|tablet|cap\.?|capsule|syp\.?|syrup|inj\.?)\s*", "", name.strip(), flags=re.IGNORECASE)
        return re.sub(r"[^a-z0-9]", "", cleaned.lower())

    @staticmethod
    def _normalize_code(value: Optional[str]) -> str:
        if not value:
            return ""
        return re.sub(r"\s+", "", value.strip()).upper()

    @staticmethod
    def _check_expiry_status(expiry_str: Optional[str]) -> str:
        """Check MM/YYYY expiry date against current UTC month/year."""
        if not expiry_str:
            return "UNKNOWN"
        match = re.match(r"^\s*(\d{2})/(\d{4})\s*$", expiry_str)
        if not match:
            return "UNPARSED_FORMAT"
        exp_month, exp_year = int(match.group(1)), int(match.group(2))
        now = datetime.now(timezone.utc)
        if (exp_year, exp_month) < (now.year, now.month):
            return "EXPIRED"
        return "VALID_NOT_EXPIRED"

    def _run_drug_name_check(
        self,
        rx: PrescriptionBillExtractionResponse,
        photo: MedicinePhotoExtractionResponse,
        audio: AudioDescriptionExtractionResponse,
    ) -> TriangulationCheck:
        rx_drug = rx.extracted_data.suspected_drug_prescribed
        photo_drug = photo.extracted_data.brand_name
        audio_drug = audio.extracted_data.suspected_drug_mentioned

        norm_map = {
            "prescription_or_bill": self._normalize_drug_name(rx_drug),
            "medicine_photo": self._normalize_drug_name(photo_drug),
            "audio_description": self._normalize_drug_name(audio_drug),
        }
        observed = {
            "prescription_or_bill": rx_drug,
            "medicine_photo": photo_drug,
            "audio_description": audio_drug,
        }

        non_empty = {v for v in norm_map.values() if v}
        if len(non_empty) == 1 and all(norm_map.values()):
            check_status = "MATCHED"
            details = "Suspected drug identity matches consistently across Prescription/Bill, Medicine Photo, and Patient Audio."
        elif len(non_empty) == 1:
            check_status = "PARTIAL_MATCH"
            details = "Available sources agree on the drug name, but one source did not specify the drug name."
        elif not non_empty:
            check_status = "INCOMPLETE"
            details = "Drug name missing across all compared sources."
        else:
            check_status = "MISMATCH"
            details = "Discrepancy detected in suspected drug name across documents; immediate reviewer verification required."

        return TriangulationCheck(
            check_name="drug_identity_3way_check",
            status=check_status,
            sources_compared=["prescription_or_bill", "medicine_photo", "audio_description"],
            observed_values=observed,
            details=details,
        )

    def _run_batch_and_expiry_checks(
        self,
        rx: PrescriptionBillExtractionResponse,
        photo: MedicinePhotoExtractionResponse,
    ) -> List[TriangulationCheck]:
        checks: List[TriangulationCheck] = []

        # Batch check
        bill_batch = rx.extracted_data.batch_number_on_bill
        photo_batch = photo.extracted_data.batch_number
        if bill_batch and photo_batch:
            matched = self._normalize_code(bill_batch) == self._normalize_code(photo_batch)
            checks.append(
                TriangulationCheck(
                    check_name="batch_number_2way_check",
                    status="MATCHED" if matched else "MISMATCH",
                    sources_compared=["prescription_or_bill", "medicine_photo"],
                    observed_values={"pharmacy_bill": bill_batch, "medicine_photo": photo_batch},
                    details="Batch number matches verbatim between pharmacy invoice and medicine packaging."
                    if matched
                    else "Batch number mismatch between pharmacy bill and medicine photo.",
                )
            )
        else:
            checks.append(
                TriangulationCheck(
                    check_name="batch_number_2way_check",
                    status="INCOMPLETE",
                    sources_compared=["prescription_or_bill", "medicine_photo"],
                    observed_values={"pharmacy_bill": bill_batch, "medicine_photo": photo_batch},
                    details="Batch number missing in one or both documents.",
                )
            )

        # Expiry check
        bill_exp = rx.extracted_data.expiry_date_on_bill
        photo_exp = photo.extracted_data.expiry_date
        exp_validity = self._check_expiry_status(photo_exp or bill_exp)
        if bill_exp and photo_exp:
            matched = self._normalize_code(bill_exp) == self._normalize_code(photo_exp)
            checks.append(
                TriangulationCheck(
                    check_name="expiry_date_2way_check",
                    status="MATCHED" if matched else "MISMATCH",
                    sources_compared=["prescription_or_bill", "medicine_photo"],
                    observed_values={
                        "pharmacy_bill": bill_exp,
                        "medicine_photo": photo_exp,
                        "shelf_life_status": exp_validity,
                    },
                    details=f"Expiry date matches verbatim ({photo_exp}; status: {exp_validity})."
                    if matched
                    else "Expiry date mismatch between pharmacy invoice and medicine packaging.",
                )
            )
        else:
            checks.append(
                TriangulationCheck(
                    check_name="expiry_date_2way_check",
                    status="INCOMPLETE",
                    sources_compared=["prescription_or_bill", "medicine_photo"],
                    observed_values={
                        "pharmacy_bill": bill_exp,
                        "medicine_photo": photo_exp,
                        "shelf_life_status": exp_validity,
                    },
                    details="Expiry date missing in one or both documents.",
                )
            )

        return checks

    @staticmethod
    def _run_clinical_safety_flags(
        history: MedicalHistoryExtractionResponse,
        rx: PrescriptionBillExtractionResponse,
        photo: MedicinePhotoExtractionResponse,
        audio: AudioDescriptionExtractionResponse,
    ) -> List[ClinicalSafetyFlag]:
        flags: List[ClinicalSafetyFlag] = []

        # 1. Allergy contraindication detection
        allergy_text = " ".join(history.extracted_data.known_allergies).lower()
        drug_corpus = " ".join(
            [
                photo.extracted_data.brand_name or "",
                rx.extracted_data.suspected_drug_prescribed or "",
                *photo.extracted_data.generic_composition,
            ]
        ).lower()

        for rule in DRUG_CLASS_CONTRAINDICATIONS:
            allergy_hit = next((kw for kw in rule["allergy_keywords"] if kw in allergy_text), None)
            drug_hit = next((kw for kw in rule["drug_keywords"] if kw in drug_corpus), None)
            if allergy_hit and drug_hit:
                flags.append(
                    ClinicalSafetyFlag(
                        severity="CRITICAL",
                        flag_code="ALLERGY_CONTRAINDICATION",
                        title=f"Known {rule['class_name']} Allergy vs. Suspected Drug Exposure",
                        evidence=[
                            f"Medical History Allergy: {history.extracted_data.known_allergies[0]}",
                            f"Medicine Photo Composition: {', '.join(photo.extracted_data.generic_composition)}",
                            f"Patient Audio Symptoms: {', '.join(audio.extracted_data.reported_symptoms)}",
                        ],
                        clinical_rationale=(
                            f"Patient has documented {rule['class_name']} sensitivity ('{allergy_hit}'), "
                            f"yet was exposed to a drug containing '{drug_hit}'. High clinical plausibility "
                            f"for an immune-mediated hypersensitivity adverse drug reaction."
                        ),
                    )
                )

        # 2. Hypersensitivity & Hepatic lab safety correlates
        eosinophil_labs = [
            lab for lab in history.extracted_data.abnormal_labs
            if "eosinophil" in lab.test_name.lower() and (lab.flag or "").upper() == "HIGH"
        ]
        if eosinophil_labs:
            lab = eosinophil_labs[0]
            flags.append(
                ClinicalSafetyFlag(
                    severity="HIGH",
                    flag_code="HYPERSENSITIVITY_LAB_CORRELATE",
                    title="Elevated Eosinophils Correlating with Cutaneous Reaction",
                    evidence=[
                        f"Lab Result: {lab.test_name} = {lab.value} {lab.unit or ''} (Ref: {lab.reference_range}, Flag: {lab.flag})",
                        f"Reported Symptoms: {', '.join(audio.extracted_data.reported_symptoms)}",
                    ],
                    clinical_rationale="Peripheral eosinophilia combined with generalized rash and intense itching supports a drug hypersensitivity reaction.",
                )
            )

        hepatic_labs = [
            lab for lab in history.extracted_data.abnormal_labs
            if any(k in lab.test_name.lower() for k in ["alt", "sgpt", "ast", "sgot", "bilirubin"])
            and (lab.flag or "").upper() == "HIGH"
        ]
        if hepatic_labs:
            flags.append(
                ClinicalSafetyFlag(
                    severity="HIGH",
                    flag_code="HEPATIC_ENZYME_ELEVATION",
                    title="Elevated Liver Transaminases Detected",
                    evidence=[
                        f"{lab.test_name}: {lab.value} {lab.unit or ''} (Ref: {lab.reference_range}, Flag: {lab.flag})"
                        for lab in hepatic_labs
                    ],
                    clinical_rationale=(
                        "Elevated baseline/concurrent ALT/AST noted. Amoxicillin-Clavulanate carries a known "
                        "risk of drug-induced liver injury (DILI); liver function follow-up is warranted."
                    ),
                )
            )

        return flags

    def triangulate_patient_case(self, patient_id: str) -> TriangulatedCaseResponse:
        """Load all 4 extracted JSONs from GCS and run deterministic cross-document triangulation."""
        history = gemini_extraction_service.get_saved_medical_history(patient_id)
        rx = gemini_extraction_service.get_saved_prescription_bill(patient_id)
        photo = gemini_extraction_service.get_saved_medicine_photo(patient_id)
        audio = gemini_extraction_service.get_saved_audio_description(patient_id)

        checks: List[TriangulationCheck] = [
            self._run_drug_name_check(rx, photo, audio),
            *self._run_batch_and_expiry_checks(rx, photo),
        ]
        safety_flags = self._run_clinical_safety_flags(history, rx, photo, audio)

        doc_statuses: Dict[str, str] = {
            "medical_history": history.verification_report.confidence_status if history.verification_report else "UNKNOWN",
            "prescription_or_bill": rx.verification_report.confidence_status if rx.verification_report else "UNKNOWN",
            "medicine_photo": photo.verification_report.confidence_status if photo.verification_report else "UNKNOWN",
            "audio_description": audio.verification_report.confidence_status if audio.verification_report else "UNKNOWN",
        }

        has_mismatch_or_review = any(c.status in ("MISMATCH", "INCOMPLETE") for c in checks) or any(
            s == "NEEDS_REVIEW" for s in doc_statuses.values()
        )
        has_critical_flag = any(f.severity == "CRITICAL" for f in safety_flags)

        if has_mismatch_or_review:
            overall_status = "NEEDS_REVIEW"
        elif has_critical_flag:
            overall_status = "VERIFIED_WITH_CRITICAL_FLAGS"
        else:
            overall_status = "VERIFIED"

        dosage_parts = [p for p in [rx.extracted_data.dosage_and_frequency, rx.extracted_data.duration] if p]

        summary = ConsolidatedCaseSummary(
            patient_age=history.extracted_data.patient_age,
            patient_sex=history.extracted_data.patient_sex,
            weight_kg=history.extracted_data.weight_kg,
            suspected_drug_brand=photo.extracted_data.brand_name or rx.extracted_data.suspected_drug_prescribed,
            active_ingredients=photo.extracted_data.generic_composition,
            batch_number=photo.extracted_data.batch_number or rx.extracted_data.batch_number_on_bill,
            expiry_date=photo.extracted_data.expiry_date or rx.extracted_data.expiry_date_on_bill,
            dosage_and_duration=" for ".join(dosage_parts) if dosage_parts else None,
            indication=rx.extracted_data.indication_or_diagnosis,
            reported_adverse_events=audio.extracted_data.reported_symptoms,
            onset_timing=audio.extracted_data.symptom_onset_timing,
            dechallenge_action=audio.extracted_data.action_taken_with_drug,
            known_allergies=history.extracted_data.known_allergies,
            concomitant_medications=history.extracted_data.concomitant_medications,
        )

        result = TriangulatedCaseResponse(
            patient_id=patient_id,
            triangulated_at=datetime.now(timezone.utc),
            overall_verification_status=overall_status,
            requires_human_review=True,
            extracted_gcs_uri=f"gs://{settings.GCS_BUCKET_NAME}/extracted-data/{patient_id}/extraction.json",
            document_verification_statuses=doc_statuses,
            triangulation_checks=checks,
            clinical_safety_flags=safety_flags,
            consolidated_summary=summary,
            source_artifacts={
                "medical_history": history.extracted_gcs_uri,
                "prescription_or_bill": rx.extracted_gcs_uri,
                "medicine_photo": photo.extracted_gcs_uri,
                "audio_description": audio.extracted_gcs_uri,
            },
        )

        result.extracted_gcs_uri = gcs_service.save_extraction_artifact(
            patient_id=patient_id,
            artifact_name="extraction",
            json_content=result.model_dump_json(indent=2),
        )

        logger.info(
            "cross_document_triangulation_completed",
            patient_id=patient_id,
            overall_status=overall_status,
            safety_flags_count=len(safety_flags),
        )
        return result

    def get_saved_triangulation(self, patient_id: str) -> TriangulatedCaseResponse:
        raw_json = gcs_service.get_extraction_artifact(patient_id=patient_id, artifact_name="extraction")
        return TriangulatedCaseResponse.model_validate_json(raw_json)

    def run_full_extraction_pipeline(self, patient_id: str) -> TriangulatedCaseResponse:
        """Orchestrate Steps 1-4 extraction followed by 4-way deterministic triangulation."""
        gemini_extraction_service.extract_medical_history(patient_id)
        gemini_extraction_service.extract_prescription_bill(patient_id)
        gemini_extraction_service.extract_medicine_photo(patient_id)
        gemini_extraction_service.extract_audio_description(patient_id)
        return self.triangulate_patient_case(patient_id)


triangulation_service = TriangulationService()
