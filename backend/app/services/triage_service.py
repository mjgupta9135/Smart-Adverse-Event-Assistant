import json
from datetime import datetime, timezone
from typing import List, Optional, Tuple

from fastapi import status
from google import genai
from google.genai import types
from google.genai.errors import APIError

from app.config.settings import settings
from app.schemas.assessment import (
    ClinicalTriageLLMOutput,
    ClinicalTriageResponse,
    SeriousnessAssessmentResult,
    WHOUMCAssessmentResult,
)
from app.services.gcs_service import gcs_service
from app.services.gemini_service import gemini_extraction_service
from app.services.naranjo_service import naranjo_assessment_service
from app.services.triangulation_service import triangulation_service
from app.services.model_armor_service import screen_model_output, screen_structured_payload
from app.utils.exceptions import AppException
from app.utils.logger import get_logger

logger = get_logger("triage_service")

TRIAGE_SYSTEM_INSTRUCTION = """You are a senior clinical pharmacovigilance safety physician performing WHO-UMC causality classification and ICH E2A regulatory seriousness triage on a verified case.

Strict Anti-Hallucination & Regulatory Rules:
1. Base every classification strictly on the provided verified JSON case bundle. NEVER invent hospitalizations, ER visits, deaths, airway compromise, or symptom recovery not documented in the input.
2. WHO-UMC Causality Rules:
   - NEVER select "Certain" unless BOTH confirmed withdrawal improvement AND satisfactory rechallenge (or definitive pharmacological proof) are documented.
   - If drug withdrawal occurred but symptom recovery (outcome_or_recovery_status) is null/pending, select "Probable/Likely" (when temporal link, prior class allergy, and objective lab correlates are strong and alternative causes are unlikely) or "Possible" (if withdrawal uncertainty makes causality less clear), and explicitly state that dechallenge outcome is pending follow-up.
3. ICH E2A Seriousness Criteria Rules:
   - Only select criteria strictly supported by the evidence: "Death", "Life-Threatening", "Hospitalization (Initial or Prolonged)", "Disability or Permanent Damage", "Congenital Anomaly / Birth Defect", or "Medically Important Event".
   - If no hospitalization/death is documented, evaluate whether the constellation of findings (e.g., documented Beta-lactam allergy exposure + generalized cutaneous hypersensitivity + elevated Eosinophils + elevated ALT/AST liver enzymes) warrants "Medically Important Event" requiring urgent medical intervention to prevent progression.
   - Set is_serious to true ONLY if ich_e2a_criteria_met is non-empty; set is_serious to false if ich_e2a_criteria_met is empty.
4. Urgency Level:
   - Use "URGENT" for critical allergy contraindications, systemic hypersensitivity with organ/hepatic enzyme elevation, or serious events requiring prompt clinical follow-up.
   - Use "HIGH" for significant non-serious safety signals requiring accelerated review.
   - Use "STANDARD" for routine mild, non-serious events without critical safety flags.
"""


class ClinicalTriageService:
    def __init__(self) -> None:
        self.client = genai.Client(
            vertexai=True,
            project=settings.GCP_PROJECT_ID,
            location=settings.GEMINI_LOCATION,
        )
        self.model = settings.GEMINI_MODEL

    @staticmethod
    def _apply_deterministic_guardrails(
        llm_output: ClinicalTriageLLMOutput,
        outcome_or_recovery_status: Optional[str],
        critical_flags_count: int,
    ) -> Tuple[WHOUMCAssessmentResult, SeriousnessAssessmentResult]:
        """Enforce hard clinical and regulatory Python guardrails over LLM triage output."""
        who_overrides: List[str] = []
        ser_overrides: List[str] = []

        # Guardrail 1: Block WHO-UMC "Certain" when dechallenge recovery is undocumented
        who_category = llm_output.who_umc_assessment.category
        if who_category == "Certain" and not outcome_or_recovery_status:
            who_category = "Probable/Likely"
            who_overrides.append("WHO_UMC_CERTAIN_DOWNGRADED_TO_PROBABLE_NULL_RECOVERY")

        who_result = WHOUMCAssessmentResult(
            category=who_category,
            criteria_breakdown=llm_output.who_umc_assessment.criteria_breakdown,
            rationale=llm_output.who_umc_assessment.rationale,
            guardrail_overrides=who_overrides,
        )

        # Guardrail 2: Sync is_serious strictly with non-empty official ICH E2A criteria
        criteria_met = list(dict.fromkeys(llm_output.seriousness_assessment.ich_e2a_criteria_met))
        is_serious = llm_output.seriousness_assessment.is_serious
        if is_serious and not criteria_met:
            is_serious = False
            ser_overrides.append("IS_SERIOUS_SET_FALSE_NO_ICH_E2A_CRITERIA_MET")
        elif not is_serious and criteria_met:
            is_serious = True
            ser_overrides.append("IS_SERIOUS_SET_TRUE_CRITERIA_PRESENT")

        # Guardrail 3: Enforce Urgency Floor when CRITICAL Sprint 4 safety flags are active
        urgency = llm_output.seriousness_assessment.urgency_level
        if critical_flags_count > 0 and urgency == "STANDARD":
            urgency = "URGENT" if is_serious else "HIGH"
            ser_overrides.append(f"URGENCY_UPGRADED_TO_{urgency}_CRITICAL_SAFETY_FLAG_PRESENT")

        ser_result = SeriousnessAssessmentResult(
            is_serious=is_serious,
            ich_e2a_criteria_met=criteria_met,
            urgency_level=urgency,
            clinical_triage_note=llm_output.seriousness_assessment.clinical_triage_note,
            guardrail_overrides=ser_overrides,
        )

        return who_result, ser_result

    def run_clinical_triage(self, patient_id: str) -> ClinicalTriageResponse:
        """Run WHO-UMC causality and ICH E2A seriousness triage using verified GCS artifacts."""
        triangulated = triangulation_service.get_saved_triangulation(patient_id)
        history = gemini_extraction_service.get_saved_medical_history(patient_id)
        audio = gemini_extraction_service.get_saved_audio_description(patient_id)

        naranjo_summary = None
        naranjo_uri = None
        try:
            saved_naranjo = naranjo_assessment_service.get_saved_naranjo(patient_id)
            naranjo_uri = saved_naranjo.assessment_gcs_uri
            naranjo_summary = {
                "total_score": saved_naranjo.naranjo_assessment.total_score,
                "category": saved_naranjo.naranjo_assessment.category,
            }
        except AppException:
            naranjo_summary = None

        critical_flags_count = sum(
            1 for flag in triangulated.clinical_safety_flags if flag.severity == "CRITICAL"
        )

        evidence_bundle = {
            "patient_id": patient_id,
            "overall_verification_status": triangulated.overall_verification_status,
            "consolidated_summary": triangulated.consolidated_summary.model_dump(),
            "clinical_safety_flags": [f.model_dump() for f in triangulated.clinical_safety_flags],
            "comorbidities": history.extracted_data.comorbidities,
            "abnormal_labs": [lab.model_dump() for lab in history.extracted_data.abnormal_labs],
            "patient_audio_english_translation": audio.extracted_data.english_translation,
            "outcome_or_recovery_status": audio.extracted_data.outcome_or_recovery_status,
            "prior_naranjo_assessment": naranjo_summary,
        }

        # Checkpoint 3: Screen consolidated case bundle via Model Armor before Gemini triage reasoning
        screen_structured_payload(
            payload=evidence_bundle,
            context=f"triage_input_{patient_id}",
            block_on_match=True,
        )

        prompt = (
            "Perform a WHO-UMC causality assessment and ICH E2A seriousness & urgency triage on this verified "
            "pharmacovigilance case bundle:\n\n"
            f"{json.dumps(evidence_bundle, indent=2)}"
        )

        logger.info("clinical_triage_started", patient_id=patient_id, model=self.model)

        try:
            response = self.client.models.generate_content(
                model=self.model,
                contents=[prompt],
                config=types.GenerateContentConfig(
                    system_instruction=TRIAGE_SYSTEM_INSTRUCTION,
                    response_mime_type="application/json",
                    response_schema=ClinicalTriageLLMOutput,
                    temperature=0.0,
                ),
            )

            if not response.text:
                raise AppException(
                    message="Gemini returned an empty response during WHO-UMC / ICH E2A triage.",
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    error_code="EMPTY_GEMINI_RESPONSE",
                )

            llm_output = ClinicalTriageLLMOutput.model_validate_json(response.text)

        except AppException:
            raise
        except APIError as exc:
            logger.error("clinical_triage_api_error", patient_id=patient_id, error=str(exc))
            raise AppException(
                message=f"Vertex AI Gemini failed during clinical triage: {exc.message}",
                status_code=status.HTTP_502_BAD_GATEWAY,
                error_code="VERTEX_GEMINI_ERROR",
            )
        except Exception as exc:
            logger.error("clinical_triage_parse_error", patient_id=patient_id, error=str(exc))
            raise AppException(
                message="Failed to parse structured WHO-UMC / ICH E2A triage output.",
                status_code=status.HTTP_502_BAD_GATEWAY,
                error_code="TRIAGE_PARSE_ERROR",
            )

        who_result, ser_result = self._apply_deterministic_guardrails(
            llm_output=llm_output,
            outcome_or_recovery_status=audio.extracted_data.outcome_or_recovery_status,
            critical_flags_count=critical_flags_count,
        )

        # Checkpoint 4: Screen Gemini-generated triage rationale and clinical note before saving to GCS
        triage_output_text = (
            f"WHO-UMC Rationale: {who_result.rationale}\n"
            f"Clinical Triage Note: {ser_result.clinical_triage_note}"
        )
        screen_model_output(
            text=triage_output_text,
            context=f"triage_output_{patient_id}",
            block_on_match=True,
        )

        result = ClinicalTriageResponse(
            patient_id=patient_id,
            model_used=self.model,
            assessed_at=datetime.now(timezone.utc),
            requires_human_review=True,
            source_extraction_gcs_uri=triangulated.extracted_gcs_uri,
            source_naranjo_gcs_uri=naranjo_uri,
            assessment_gcs_uri=f"gs://{settings.GCS_BUCKET_NAME}/extracted-data/{patient_id}/clinical_triage.json",
            active_critical_flags_count=critical_flags_count,
            who_umc_assessment=who_result,
            seriousness_assessment=ser_result,
        )

        result.assessment_gcs_uri = gcs_service.save_extraction_artifact(
            patient_id=patient_id,
            artifact_name="clinical_triage",
            json_content=result.model_dump_json(indent=2),
        )

        logger.info(
            "clinical_triage_completed",
            patient_id=patient_id,
            who_umc_category=who_result.category,
            is_serious=ser_result.is_serious,
            urgency_level=ser_result.urgency_level,
        )
        return result

    def get_saved_triage(self, patient_id: str) -> ClinicalTriageResponse:
        raw_json = gcs_service.get_extraction_artifact(patient_id=patient_id, artifact_name="clinical_triage")
        return ClinicalTriageResponse.model_validate_json(raw_json)


clinical_triage_service = ClinicalTriageService()
