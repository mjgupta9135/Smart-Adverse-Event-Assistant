import json
import re
from datetime import datetime, timezone
from difflib import SequenceMatcher
from typing import Dict, List, Literal, Optional, Tuple

from google import genai
from google.genai import types
from pydantic import BaseModel, Field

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
from app.services.model_armor_service import screen_structured_payload
from app.utils.logger import get_logger

logger = get_logger("triangulation_service")

MONTH_MAP = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}

# Universal pharmaceutical dosage-form & salt words (not drug-specific)
GENERIC_FORMULATION_WORDS = {
    "tablet", "tablets", "capsule", "capsules", "syrup", "suspension", "injection",
    "cream", "ointment", "drops", "inhaler", "spray", "patch", "oral", "topical",
    "sodium", "potassium", "calcium", "magnesium", "chloride", "hydrochloride",
    "sulfate", "sulphate", "phosphate", "maleate", "tartrate", "mesylate", "besylate",
    "acetate", "citrate", "nitrate", "oxide", "acid", "extended", "release", "plus",
    "forte", "extra", "daily", "dose", "medicine", "drug",
}

ALLERGY_VERIFIER_SYSTEM_INSTRUCTION = """You are a clinical pharmacologist performing a strict allergy contraindication and pharmacological cross-reactivity check for pharmacovigilance triage.

Rules:
1. Evaluate ONLY the provided patient known_allergies list against the suspected_drug_brand and active_ingredients.
2. Flag is_contraindicated_or_cross_reactive = true ONLY if there is an established direct match OR a clinically recognized pharmacological class cross-reactivity (e.g., same chemical class, shared active moiety, or well-established cross-allergy).
3. Do NOT invent allergies or ingredients not present in the input.
4. Set matched_allergy_index to the exact 0-based index from known_allergies that triggered the match (or null if no match).
5. Keep clinical_rationale concise, objective, and grounded strictly in the input data.
"""


class AllergyCrossReactivityItem(BaseModel):
    matched_allergy_index: int = Field(..., ge=0, description="0-based index in known_allergies")
    matched_suspect_substance: str = Field(..., description="Exact drug or active ingredient from the suspect exposure")
    pharmacological_class: str = Field(..., description="Pharmacological class or mechanism linking the allergy and suspect drug")
    match_type: Literal["DIRECT_MATCH", "CLASS_CROSS_REACTIVITY"]
    clinical_rationale: str = Field(..., description="Concise, objective clinical rationale for the contraindication alert")


class AllergyCrossReactivityOutput(BaseModel):
    is_contraindicated_or_cross_reactive: bool
    matches: List[AllergyCrossReactivityItem] = Field(default_factory=list)


class TriangulationService:
    def __init__(self) -> None:
        self.client = genai.Client(
            vertexai=True,
            project=settings.GCP_PROJECT_ID,
            location=settings.GEMINI_LOCATION,
        )
        self.model = settings.GEMINI_MODEL

    @staticmethod
    def _normalize_drug_name(name: Optional[str]) -> str:
        if not name:
            return ""
        cleaned = re.sub(
            r"^(tab\.?|tablet|cap\.?|capsule|syp\.?|syrup|susp\.?|suspension|inj\.?|injection|gel|cream|oint\.?|ointment|drops?)\s*",
            "",
            name.strip(),
            flags=re.IGNORECASE,
        )
        return re.sub(r"[^a-z0-9]", "", cleaned.lower())

    @staticmethod
    def _is_meaningful_allergy(entry: str) -> bool:
        """Filter out explicit negative statements such as 'None' or 'NKDA'."""
        norm = re.sub(r"[^a-z\s]", "", entry.strip().lower()).strip()
        if not norm:
            return False
        if norm in {"none", "nil", "na", "nkda", "nka", "no", "not known", "unknown"}:
            return False
        if norm.startswith(("no known", "no drug allerg", "no allerg", "no history of allerg")):
            return False
        return True

    @staticmethod
    def _extract_tokens(texts: List[Optional[str]]) -> List[str]:
        tokens: List[str] = []
        seen = set()
        for text in texts:
            if not text:
                continue
            for tok in re.findall(r"[a-zA-Z]{4,}", text.lower()):
                if tok in GENERIC_FORMULATION_WORDS or tok in seen:
                    continue
                seen.add(tok)
                tokens.append(tok)
        return tokens

    @staticmethod
    def _is_drug_match(printed_norm: str, candidate_norm: str, allow_phonetic: bool = False) -> bool:
        if not printed_norm or not candidate_norm:
            return False
        if printed_norm == candidate_norm or printed_norm in candidate_norm or candidate_norm in printed_norm:
            return True
        if allow_phonetic:
            nums_a = re.findall(r"\d+", printed_norm)
            nums_b = re.findall(r"\d+", candidate_norm)
            if nums_a and nums_b and nums_a != nums_b:
                return False
            alpha_a = re.sub(r"\d+", "", printed_norm)
            alpha_b = re.sub(r"\d+", "", candidate_norm)
            if not alpha_a or not alpha_b:
                return False
            return SequenceMatcher(None, alpha_a, alpha_b).ratio() >= 0.85
        return False

    @staticmethod
    def _normalize_code(value: Optional[str]) -> str:
        if not value:
            return ""
        return re.sub(r"\s+", "", value.strip()).upper()

    @staticmethod
    def _parse_expiry_month_year(expiry_str: Optional[str]) -> Optional[Tuple[int, int]]:
        """Parse common pharmaceutical expiry formats (MM/YYYY, MM-YYYY, MM/YY, YYYY-MM, DD/MM/YYYY, MMM YYYY)."""
        if not expiry_str:
            return None
        s = expiry_str.strip()

        m = re.match(r"^(\d{1,2})[/-](\d{4})$", s)
        if m:
            month, year = int(m.group(1)), int(m.group(2))
            if 1 <= month <= 12:
                return (year, month)

        m = re.match(r"^(\d{1,2})[/-](\d{2})$", s)
        if m:
            month, year = int(m.group(1)), 2000 + int(m.group(2))
            if 1 <= month <= 12:
                return (year, month)

        m = re.match(r"^(\d{4})[/-](\d{1,2})$", s)
        if m:
            year, month = int(m.group(1)), int(m.group(2))
            if 1 <= month <= 12:
                return (year, month)

        m = re.match(r"^(\d{1,2})[/-](\d{1,2})[/-](\d{4})$", s)
        if m:
            month, year = int(m.group(2)), int(m.group(3))
            if 1 <= month <= 12:
                return (year, month)

        m = re.match(r"^([A-Za-z]{3})[a-z]*[\s/-]+(\d{2,4})$", s)
        if m:
            mon_key = m.group(1).lower()
            if mon_key in MONTH_MAP:
                year_raw = int(m.group(2))
                year = 2000 + year_raw if year_raw < 100 else year_raw
                return (year, MONTH_MAP[mon_key])

        return None

    def _check_expiry_status(self, expiry_str: Optional[str]) -> str:
        if not expiry_str:
            return "UNKNOWN"
        parsed = self._parse_expiry_month_year(expiry_str)
        if not parsed:
            return "UNPARSED_FORMAT"
        now = datetime.now(timezone.utc)
        if parsed < (now.year, now.month):
            return "EXPIRED"
        return "VALID_NOT_EXPIRED"

    def _audio_matches_drug(
        self,
        audio_norm: str,
        anchor_norm: str,
        generic_composition: List[str],
    ) -> Tuple[bool, str]:
        if self._is_drug_match(anchor_norm, audio_norm, allow_phonetic=False):
            return True, "exact"
        if self._is_drug_match(anchor_norm, audio_norm, allow_phonetic=True):
            return True, "phonetic_brand"

        for ingredient in generic_composition:
            ing_norm = self._normalize_drug_name(ingredient)
            ing_alpha = re.sub(r"\d+(mg|mcg|g|ml|iu)?", "", ing_norm)
            if len(ing_alpha) >= 4 and self._is_drug_match(ing_alpha, audio_norm, allow_phonetic=True):
                return True, "generic_ingredient"

        return False, "none"

    def _run_drug_name_check(
        self,
        rx: PrescriptionBillExtractionResponse,
        photo: MedicinePhotoExtractionResponse,
        audio: AudioDescriptionExtractionResponse,
    ) -> TriangulationCheck:
        rx_drug = rx.extracted_data.suspected_drug_prescribed
        photo_drug = photo.extracted_data.brand_name
        audio_drug = audio.extracted_data.suspected_drug_mentioned
        generics = photo.extracted_data.generic_composition

        rx_norm = self._normalize_drug_name(rx_drug)
        photo_norm = self._normalize_drug_name(photo_drug)
        audio_norm = self._normalize_drug_name(audio_drug)

        observed = {
            "prescription_or_bill": rx_drug,
            "medicine_photo": photo_drug,
            "audio_description": audio_drug,
        }

        if not any([rx_norm, photo_norm, audio_norm]):
            check_status = "INCOMPLETE"
            details = "Drug name missing across all compared sources."
        elif rx_norm and photo_norm:
            printed_match = self._is_drug_match(photo_norm, rx_norm, allow_phonetic=False) or any(
                self._is_drug_match(self._normalize_drug_name(ing), rx_norm, allow_phonetic=False)
                for ing in generics
            )
            if not printed_match:
                check_status = "MISMATCH"
                details = "Discrepancy detected between Prescription/Bill and Medicine Photo; immediate reviewer verification required."
            elif not audio_norm:
                check_status = "PARTIAL_MATCH"
                details = "Prescription/Bill and Medicine Photo match; drug name was not specified in patient audio."
            else:
                audio_ok, match_kind = self._audio_matches_drug(audio_norm, photo_norm, generics)
                if audio_ok:
                    check_status = "MATCHED"
                    if match_kind == "exact":
                        details = "Suspected drug identity matches consistently across Prescription/Bill, Medicine Photo, and Patient Audio."
                    elif match_kind == "phonetic_brand":
                        details = "Suspected drug matches strictly between Prescription/Bill and Medicine Photo, and matches Patient Audio phonetically."
                    else:
                        details = "Suspected drug matches across Prescription/Bill and Medicine Photo, and Patient Audio matches the active generic ingredient."
                else:
                    check_status = "MISMATCH"
                    details = "Patient audio drug name does not match printed Prescription/Bill and Medicine Photo; reviewer verification required."
        else:
            anchor = photo_norm or rx_norm
            if anchor and audio_norm:
                audio_ok, _ = self._audio_matches_drug(audio_norm, anchor, generics)
                if audio_ok:
                    check_status = "PARTIAL_MATCH"
                    details = "Available printed source and Patient Audio agree on the drug identity, but one printed source is missing."
                else:
                    check_status = "MISMATCH"
                    details = "Discrepancy detected between available printed source and Patient Audio."
            else:
                check_status = "PARTIAL_MATCH"
                details = "Only one source specified a drug name; remaining sources are missing drug identity."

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
    ) -> Tuple[List[TriangulationCheck], str]:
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
            bill_ym = self._parse_expiry_month_year(bill_exp)
            photo_ym = self._parse_expiry_month_year(photo_exp)
            matched = (
                (bill_ym == photo_ym)
                if (bill_ym and photo_ym)
                else (self._normalize_code(bill_exp) == self._normalize_code(photo_exp))
            )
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
                    details=f"Expiry date matches ({photo_exp}; status: {exp_validity})."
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

        return checks, exp_validity

    def _evaluate_universal_allergy_contraindications(
        self,
        active_allergies: List[str],
        suspect_brand: Optional[str],
        rx_drug: Optional[str],
        active_ingredients: List[str],
        symptoms_str: str,
    ) -> List[ClinicalSafetyFlag]:
        """Dynamic, drug-agnostic allergy & cross-reactivity check (works for any medication globally)."""
        flags: List[ClinicalSafetyFlag] = []
        if not active_allergies or not any([suspect_brand, rx_drug, active_ingredients]):
            return flags

        composition_str = ", ".join(active_ingredients) or suspect_brand or rx_drug or "not specified"
        payload = {
            "known_allergies": [
                {"index": idx, "entry": entry} for idx, entry in enumerate(active_allergies)
            ],
            "suspected_exposure": {
                "brand_name": suspect_brand,
                "prescribed_name": rx_drug,
                "active_ingredients": active_ingredients,
            },
        }

        try:
            response = self.client.models.generate_content(
                model=self.model,
                contents=[
                    "Check whether any entry in known_allergies is a direct allergy match or clinically established "
                    "pharmacological class cross-reactivity with suspected_exposure:\n\n"
                    f"{json.dumps(payload, indent=2)}"
                ],
                config=types.GenerateContentConfig(
                    system_instruction=ALLERGY_VERIFIER_SYSTEM_INSTRUCTION,
                    response_mime_type="application/json",
                    response_schema=AllergyCrossReactivityOutput,
                    temperature=0.0,
                ),
            )

            if response.text:
                parsed = AllergyCrossReactivityOutput.model_validate_json(response.text)
                if parsed.is_contraindicated_or_cross_reactive:
                    seen_indices = set()
                    for item in parsed.matches:
                        # Deterministic Guardrail: verify index exists verbatim in patient allergies
                        if not (0 <= item.matched_allergy_index < len(active_allergies)):
                            continue
                        if item.matched_allergy_index in seen_indices:
                            continue
                        seen_indices.add(item.matched_allergy_index)

                        verbatim_allergy = active_allergies[item.matched_allergy_index]
                        flags.append(
                            ClinicalSafetyFlag(
                                severity="CRITICAL",
                                flag_code="ALLERGY_CONTRAINDICATION",
                                title=f"Known {item.pharmacological_class} Allergy vs. Suspected Drug Exposure",
                                evidence=[
                                    f"Medical History Allergy: {verbatim_allergy}",
                                    f"Suspected Drug / Composition: {composition_str}",
                                    f"Patient Audio Symptoms: {symptoms_str}",
                                ],
                                clinical_rationale=item.clinical_rationale,
                            )
                        )
                return flags

        except Exception as exc:
            logger.warning("universal_allergy_check_fallback_triggered", error=str(exc))

        # Graceful offline fallback: direct token overlap if API call transiently fails
        drug_tokens = self._extract_tokens([suspect_brand, rx_drug, *active_ingredients])
        for allergy_entry in active_allergies:
            allergy_tokens = self._extract_tokens([allergy_entry])
            for d_tok in drug_tokens:
                if any(d_tok == a_tok or SequenceMatcher(None, d_tok, a_tok).ratio() >= 0.88 for a_tok in allergy_tokens):
                    flags.append(
                        ClinicalSafetyFlag(
                            severity="CRITICAL",
                            flag_code="ALLERGY_CONTRAINDICATION",
                            title=f"Documented Allergy Match ({d_tok.title()}) vs. Suspected Exposure",
                            evidence=[
                                f"Medical History Allergy: {allergy_entry}",
                                f"Suspected Drug / Composition: {composition_str}",
                                f"Patient Audio Symptoms: {symptoms_str}",
                            ],
                            clinical_rationale=(
                                f"Documented patient allergy directly matches suspected substance '{d_tok}'. "
                                "High clinical plausibility for a recurrent drug hypersensitivity reaction."
                            ),
                        )
                    )
                    break

        return flags

    def _run_clinical_safety_flags(
        self,
        history: MedicalHistoryExtractionResponse,
        rx: PrescriptionBillExtractionResponse,
        photo: MedicinePhotoExtractionResponse,
        audio: AudioDescriptionExtractionResponse,
        expiry_status: str,
    ) -> List[ClinicalSafetyFlag]:
        flags: List[ClinicalSafetyFlag] = []

        suspect_label = (
            photo.extracted_data.brand_name
            or rx.extracted_data.suspected_drug_prescribed
            or "the suspected medication"
        )
        symptoms_list = audio.extracted_data.reported_symptoms or []
        symptoms_str = ", ".join(symptoms_list) if symptoms_list else "not specified"

        # 1. Universal Drug-Agnostic Allergy & Cross-Reactivity Check
        active_allergies = [
            a for a in (history.extracted_data.known_allergies or []) if self._is_meaningful_allergy(a)
        ]
        flags.extend(
            self._evaluate_universal_allergy_contraindications(
                active_allergies=active_allergies,
                suspect_brand=photo.extracted_data.brand_name,
                rx_drug=rx.extracted_data.suspected_drug_prescribed,
                active_ingredients=photo.extracted_data.generic_composition,
                symptoms_str=symptoms_str,
            )
        )

        # 2. Expired Medication Exposure Check (Universal)
        if expiry_status == "EXPIRED":
            exp_val = photo.extracted_data.expiry_date or rx.extracted_data.expiry_date_on_bill
            flags.append(
                ClinicalSafetyFlag(
                    severity="HIGH",
                    flag_code="EXPIRED_MEDICATION_EXPOSURE",
                    title="Suspected Exposure to Expired Medication",
                    evidence=[
                        f"Suspected Drug: {suspect_label}",
                        f"Documented Expiry Date: {exp_val} (Status: EXPIRED)",
                    ],
                    clinical_rationale=(
                        f"{suspect_label} appears to be past its labeled expiry date ({exp_val}). "
                        "Evaluate for product degradation, reduced therapeutic efficacy, or quality-related adverse events."
                    ),
                )
            )

        # 3. Universal Clinical Pathology / Organ-Safety Signals (drug-agnostic biomarkers)
        abnormal_labs = history.extracted_data.abnormal_labs or []

        eosinophil_labs = [
            lab for lab in abnormal_labs
            if "eosinophil" in lab.test_name.lower() and (lab.flag or "").upper() == "HIGH"
        ]
        if eosinophil_labs:
            lab = eosinophil_labs[0]
            flags.append(
                ClinicalSafetyFlag(
                    severity="HIGH",
                    flag_code="HYPERSENSITIVITY_LAB_CORRELATE",
                    title="Elevated Eosinophils Correlating with Reported Adverse Reaction",
                    evidence=[
                        f"Lab Result: {lab.test_name} = {lab.value} {lab.unit or ''} (Ref: {lab.reference_range}, Flag: {lab.flag})",
                        f"Reported Symptoms: {symptoms_str}",
                    ],
                    clinical_rationale=(
                        f"Peripheral eosinophilia alongside reported symptoms ({symptoms_str}) following "
                        f"{suspect_label} exposure supports a drug-induced hypersensitivity reaction."
                    ),
                )
            )

        hepatic_labs = [
            lab for lab in abnormal_labs
            if any(k in lab.test_name.lower() for k in ["alt", "sgpt", "ast", "sgot", "bilirubin", "alp", "alkaline phosphatase", "ggt"])
            and (lab.flag or "").upper() == "HIGH"
        ]
        if hepatic_labs:
            flags.append(
                ClinicalSafetyFlag(
                    severity="HIGH",
                    flag_code="HEPATIC_ENZYME_ELEVATION",
                    title="Elevated Liver Function Markers Detected",
                    evidence=[
                        f"{lab.test_name}: {lab.value} {lab.unit or ''} (Ref: {lab.reference_range}, Flag: {lab.flag})"
                        for lab in hepatic_labs
                    ],
                    clinical_rationale=(
                        f"Elevated baseline/concurrent hepatic markers noted alongside {suspect_label} exposure. "
                        "Evaluate for potential drug-induced liver injury (DILI); liver function follow-up is warranted."
                    ),
                )
            )

        renal_labs = [
            lab for lab in abnormal_labs
            if (
                any(k in lab.test_name.lower() for k in ["creatinine", "bun", "urea"])
                and (lab.flag or "").upper() == "HIGH"
            )
            or ("egfr" in lab.test_name.lower() and (lab.flag or "").upper() == "LOW")
        ]
        if renal_labs:
            flags.append(
                ClinicalSafetyFlag(
                    severity="HIGH",
                    flag_code="RENAL_FUNCTION_ABNORMALITY",
                    title="Abnormal Renal Function Markers Detected",
                    evidence=[
                        f"{lab.test_name}: {lab.value} {lab.unit or ''} (Ref: {lab.reference_range}, Flag: {lab.flag})"
                        for lab in renal_labs
                    ],
                    clinical_rationale=(
                        f"Abnormal renal markers noted alongside {suspect_label} exposure. "
                        "Evaluate for potential drug-induced nephrotoxicity or impaired renal drug clearance."
                    ),
                )
            )

        cytopenia_labs = [
            lab for lab in abnormal_labs
            if any(k in lab.test_name.lower() for k in ["wbc", "white blood", "neutrophil", "anc", "platelet", "hemoglobin", "hb"])
            and (lab.flag or "").upper() == "LOW"
        ]
        if cytopenia_labs:
            flags.append(
                ClinicalSafetyFlag(
                    severity="HIGH",
                    flag_code="HEMATOLOGIC_CYTOPENIA_SIGNAL",
                    title="Decreased Hematologic Cell Counts Detected",
                    evidence=[
                        f"{lab.test_name}: {lab.value} {lab.unit or ''} (Ref: {lab.reference_range}, Flag: {lab.flag})"
                        for lab in cytopenia_labs
                    ],
                    clinical_rationale=(
                        f"Low hematologic parameters noted alongside {suspect_label} exposure. "
                        "Evaluate for potential drug-induced cytopenia (e.g., neutropenia, thrombocytopenia, or anemia)."
                    ),
                )
            )

        return flags

    def triangulate_patient_case(self, patient_id: str) -> TriangulatedCaseResponse:
        """Load all 4 extracted JSONs from GCS and run universal cross-document triangulation."""
        history = gemini_extraction_service.get_saved_medical_history(patient_id)
        rx = gemini_extraction_service.get_saved_prescription_bill(patient_id)
        photo = gemini_extraction_service.get_saved_medicine_photo(patient_id)
        audio = gemini_extraction_service.get_saved_audio_description(patient_id)

        # Checkpoint 2: Per-field parallel screening of audio & extracted docs before Gemini reasoning
        screen_structured_payload(
            payload=audio.extracted_data.model_dump(exclude_none=True),
            context=f"triangulation_audio_{patient_id}",
            block_on_match=True,
        )
        screen_structured_payload(
            payload={
                "medical_history": history.extracted_data.model_dump(exclude_none=True),
                "prescription_or_bill": rx.extracted_data.model_dump(exclude_none=True),
                "medicine_photo": photo.extracted_data.model_dump(exclude_none=True),
            },
            context=f"triangulation_docs_{patient_id}",
            block_on_match=True,
        )

        batch_expiry_checks, expiry_status = self._run_batch_and_expiry_checks(rx, photo)
        checks: List[TriangulationCheck] = [
            self._run_drug_name_check(rx, photo, audio),
            *batch_expiry_checks,
        ]
        safety_flags = self._run_clinical_safety_flags(history, rx, photo, audio, expiry_status)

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
        """Orchestrate Steps 1-4 extraction followed by 4-way triangulation."""
        gemini_extraction_service.extract_medical_history(patient_id)
        gemini_extraction_service.extract_prescription_bill(patient_id)
        gemini_extraction_service.extract_medicine_photo(patient_id)
        gemini_extraction_service.extract_audio_description(patient_id)
        return self.triangulate_patient_case(patient_id)


triangulation_service = TriangulationService()