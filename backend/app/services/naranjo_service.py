import json
from datetime import datetime, timezone
from typing import Dict, List, Optional, Tuple

from fastapi import status
from google import genai
from google.genai import types
from google.genai.errors import APIError

from app.config.settings import settings
from app.schemas.assessment import (
    NaranjoAssessmentResponse,
    NaranjoAssessmentResult,
    NaranjoLLMOutput,
    NaranjoQuestionEvaluated,
    NaranjoQuestionInput,
)
from app.services.gcs_service import gcs_service
from app.services.gemini_service import gemini_extraction_service
from app.services.triangulation_service import triangulation_service
from app.services.model_armor_service import screen_structured_payload
from app.utils.exceptions import AppException
from app.utils.logger import get_logger

logger = get_logger("naranjo_service")

# Single Source of Truth: Official 1981 Naranjo ADR Probability Scale
NARANJO_MATRIX: Dict[int, Tuple[str, Dict[str, int]]] = {
    1: ("Are there previous conclusive reports on this reaction?", {"Yes": 1, "No": 0, "Do Not Know": 0}),
    2: ("Did the adverse event appear after the suspected drug was administered?", {"Yes": 2, "No": -1, "Do Not Know": 0}),
    3: ("Did the adverse reaction improve when the drug was discontinued or a specific antagonist was administered?", {"Yes": 1, "No": 0, "Do Not Know": 0}),
    4: ("Did the adverse reaction reappear when the drug was readministered?", {"Yes": 2, "No": -1, "Do Not Know": 0}),
    5: ("Are there alternative causes (other than the drug) that could on their own have caused the reaction?", {"Yes": -1, "No": 2, "Do Not Know": 0}),
    6: ("Did the reaction reappear when a placebo was given?", {"Yes": -1, "No": 1, "Do Not Know": 0}),
    7: ("Was the drug detected in the blood (or other fluids) in concentrations known to be toxic?", {"Yes": 1, "No": 0, "Do Not Know": 0}),
    8: ("Was the reaction more severe when the dose was increased or less severe when the dose was decreased?", {"Yes": 1, "No": 0, "Do Not Know": 0}),
    9: ("Did the patient have a similar reaction to the same or similar drugs in any previous exposure?", {"Yes": 1, "No": 0, "Do Not Know": 0}),
    10: ("Was the adverse event confirmed by any objective evidence?", {"Yes": 1, "No": 0, "Do Not Know": 0}),
}

NARANJO_SYSTEM_INSTRUCTION = """You are a clinical pharmacovigilance specialist evaluating a verified adverse event case using the official 10-question Naranjo Adverse Drug Reaction Probability Scale.

Strict Anti-Hallucination & Clinical Rules:
1. Answer ALL 10 numbered questions provided in the prompt using ONLY facts from the supplied JSON case bundle.
2. Allowed answers are strictly: "Yes", "No", or "Do Not Know".
3. Question 3 (Dechallenge improvement): If outcome_or_recovery_status is null or symptom improvement after stopping the drug is not explicitly stated, you MUST answer "Do Not Know". Stopping the medicine alone is NOT proof of improvement.
4. Questions 4, 6, 7, and 8 (Rechallenge, Placebo, Toxic blood levels, Dose titration): If not performed or not documented in the case bundle, you MUST answer "Do Not Know". Never answer "No" for Q6 unless a placebo was actually administered.
5. Question 9 (Prior similar reaction): Check documented drug-class allergies (e.g., prior Penicillin/Ampicillin reaction when exposed to Amoxicillin).
6. Question 10 (Objective evidence): Check documented objective laboratory abnormalities (e.g., elevated Eosinophils, ALT, AST) or clinical safety flags.
7. Provide a concise evidence_basis and source_reference for every question.
"""


class NaranjoAssessmentService:
    def __init__(self) -> None:
        self.client = genai.Client(
            vertexai=True,
            project=settings.GCP_PROJECT_ID,
            location=settings.GEMINI_LOCATION,
        )
        self.model = settings.GEMINI_MODEL

    @staticmethod
    def _format_questions_for_prompt() -> str:
        """Render the exact 10 official questions from NARANJO_MATRIX for prompt injection."""
        return "\n".join(f"Q{num}. {q_text}" for num, (q_text, _) in NARANJO_MATRIX.items())

    @staticmethod
    def _compute_deterministically(
        responses: List[NaranjoQuestionInput],
        outcome_or_recovery_status: Optional[str],
    ) -> NaranjoAssessmentResult:
        """Deterministically score all 10 Naranjo answers in Python and enforce hard clinical guardrails."""
        by_num = {r.question_number: r for r in responses}
        evaluated: List[NaranjoQuestionEvaluated] = []
        guardrail_overrides: List[str] = []
        total_score = 0

        for q_num in range(1, 11):
            q_text, score_map = NARANJO_MATRIX[q_num]
            item = by_num.get(q_num)

            if item:
                ans = item.answer
                basis = item.evidence_basis
                src_ref = item.source_reference
            else:
                ans = "Do Not Know"
                basis = "Missing from model output; defaulted deterministically to Do Not Know."
                src_ref = "python_fallback"
                guardrail_overrides.append(f"Q{q_num}_MISSING_DEFAULTED_TO_DNK")

            # Hard Python Guardrail: Block assumed dechallenge recovery when audio outcome is null
            if q_num == 3 and not outcome_or_recovery_status and ans == "Yes":
                ans = "Do Not Know"
                basis = (
                    "Overridden by deterministic Python guardrail: patient stopped the drug, "
                    "but outcome_or_recovery_status is null (symptom improvement not documented)."
                )
                src_ref = "python_guardrail_override"
                guardrail_overrides.append("Q3_OVERRIDDEN_TO_DNK_NULL_RECOVERY_STATUS")

            pts = score_map[ans]
            total_score += pts

            evaluated.append(
                NaranjoQuestionEvaluated(
                    question_number=q_num,
                    question_text=q_text,
                    answer=ans,
                    score=pts,
                    evidence_basis=basis,
                    source_reference=src_ref,
                )
            )

        if total_score >= 9:
            category = "Definite"
        elif total_score >= 5:
            category = "Probable"
        elif total_score >= 1:
            category = "Possible"
        else:
            category = "Doubtful"

        return NaranjoAssessmentResult(
            total_score=total_score,
            category=category,
            guardrail_overrides=guardrail_overrides,
            items=evaluated,
        )

    def evaluate_naranjo(self, patient_id: str) -> NaranjoAssessmentResponse:
        """Run Hybrid AI + Deterministic Python Naranjo scoring using verified Sprint 4 GCS artifacts."""
        triangulated = triangulation_service.get_saved_triangulation(patient_id)
        history = gemini_extraction_service.get_saved_medical_history(patient_id)
        audio = gemini_extraction_service.get_saved_audio_description(patient_id)

        evidence_bundle = {
            "patient_id": patient_id,
            "overall_verification_status": triangulated.overall_verification_status,
            "consolidated_summary": triangulated.consolidated_summary.model_dump(),
            "clinical_safety_flags": [f.model_dump() for f in triangulated.clinical_safety_flags],
            "comorbidities": history.extracted_data.comorbidities,
            "abnormal_labs": [lab.model_dump() for lab in history.extracted_data.abnormal_labs],
            "patient_audio_english_translation": audio.extracted_data.english_translation,
            "outcome_or_recovery_status": audio.extracted_data.outcome_or_recovery_status,
        }

        # Checkpoint 3: Screen consolidated case bundle via Model Armor before Gemini Naranjo reasoning
        screen_structured_payload(
            payload=evidence_bundle,
            context=f"naranjo_input_{patient_id}",
            block_on_match=True,
        )

        prompt = (
            "Evaluate the following verified pharmacovigilance case against these exact 10 Naranjo Algorithm questions:\n\n"
            f"{self._format_questions_for_prompt()}\n\n"
            "Verified Patient Case Bundle:\n"
            f"{json.dumps(evidence_bundle, indent=2)}"
        )

        logger.info("naranjo_assessment_started", patient_id=patient_id, model=self.model)

        try:
            response = self.client.models.generate_content(
                model=self.model,
                contents=[prompt],
                config=types.GenerateContentConfig(
                    system_instruction=NARANJO_SYSTEM_INSTRUCTION,
                    response_mime_type="application/json",
                    response_schema=NaranjoLLMOutput,
                    temperature=0.0,
                ),
            )

            if not response.text:
                raise AppException(
                    message="Gemini returned an empty response during Naranjo evaluation.",
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    error_code="EMPTY_GEMINI_RESPONSE",
                )

            llm_output = NaranjoLLMOutput.model_validate_json(response.text)

        except AppException:
            raise
        except APIError as exc:
            logger.error("naranjo_api_error", patient_id=patient_id, error=str(exc))
            raise AppException(
                message=f"Vertex AI Gemini failed during Naranjo evaluation: {exc.message}",
                status_code=status.HTTP_502_BAD_GATEWAY,
                error_code="VERTEX_GEMINI_ERROR",
            )
        except Exception as exc:
            logger.error("naranjo_parse_error", patient_id=patient_id, error=str(exc))
            raise AppException(
                message="Failed to parse structured Naranjo output from Gemini.",
                status_code=status.HTTP_502_BAD_GATEWAY,
                error_code="NARANJO_PARSE_ERROR",
            )

        naranjo_result = self._compute_deterministically(
            responses=llm_output.naranjo_responses,
            outcome_or_recovery_status=audio.extracted_data.outcome_or_recovery_status,
        )

        result = NaranjoAssessmentResponse(
            patient_id=patient_id,
            model_used=self.model,
            assessed_at=datetime.now(timezone.utc),
            requires_human_review=True,
            source_extraction_gcs_uri=triangulated.extracted_gcs_uri,
            assessment_gcs_uri=f"gs://{settings.GCS_BUCKET_NAME}/extracted-data/{patient_id}/naranjo_assessment.json",
            naranjo_assessment=naranjo_result,
        )

        result.assessment_gcs_uri = gcs_service.save_extraction_artifact(
            patient_id=patient_id,
            artifact_name="naranjo_assessment",
            json_content=result.model_dump_json(indent=2),
        )

        logger.info(
            "naranjo_assessment_completed",
            patient_id=patient_id,
            total_score=naranjo_result.total_score,
            category=naranjo_result.category,
            overrides_count=len(naranjo_result.guardrail_overrides),
        )
        return result

    def get_saved_naranjo(self, patient_id: str) -> NaranjoAssessmentResponse:
        raw_json = gcs_service.get_extraction_artifact(patient_id=patient_id, artifact_name="naranjo_assessment")
        return NaranjoAssessmentResponse.model_validate_json(raw_json)


naranjo_assessment_service = NaranjoAssessmentService()