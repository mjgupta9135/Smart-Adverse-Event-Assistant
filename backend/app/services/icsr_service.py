import json
from datetime import datetime, timezone
from typing import List, Optional

from fastapi import status
from google import genai
from google.genai import types
from google.genai.errors import APIError

from app.config.settings import settings
from app.schemas.assessment import (
    DraftAdverseEventTerm,
    E2BDrugSection,
    E2BLabSection,
    E2BNarrativeSection,
    E2BPatientSection,
    E2BReactionSection,
    ICSRDraftLLMOutput,
    ICSRMasterAssessmentResponse,
)
from app.services.gcs_service import gcs_service
from app.services.gemini_service import gemini_extraction_service
from app.services.naranjo_service import naranjo_assessment_service
from app.services.triangulation_service import triangulation_service
from app.services.triage_service import clinical_triage_service
from app.services.model_armor_service import screen_model_output, screen_structured_payload
from app.utils.exceptions import AppException
from app.utils.logger import get_logger

logger = get_logger("icsr_service")

ICSR_SYSTEM_INSTRUCTION = """You are a senior pharmacovigilance medical writer drafting Section H.1 (Case Narrative) and Section E (Draft Adverse Event Terms) of an ICH E2B(R3)-aligned Individual Case Safety Report (ICSR).

Strict Anti-Hallucination & Scope Rules:
1. Use ONLY verified facts from the provided JSON case bundle. NEVER invent dates, hospitalizations, recovery outcomes, concomitant drugs, or lab values not present in the input.
2. Case Narrative (Section H.1):
   - Write one concise, objective, chronological third-person medical narrative.
   - Explicitly include the patient's age/sex, indication, exact suspect drug brand name, active ingredients, batch number, dosage/duration, symptom onset timing, reported symptoms, documented prior allergies, abnormal lab values, current dechallenge action, and explicitly state when recovery outcome is not yet documented.
   - Reference the verified Naranjo and WHO-UMC causality determinations and ICH E2A seriousness triage accurately.
3. Adverse Event Terms (Section E):
   - Map ONLY the exact symptoms listed in reported_adverse_events into standardized clinical Preferred Terms and System Organ Classes.
   - NEVER invent numeric MedDRA codes (e.g., do not output 8-digit LLT/PT numbers).
4. Follow-Up Questions & Reviewer Action Items:
   - Keep them strictly scoped to actual missing clinical gaps and safety flags in this case (e.g., post-dechallenge symptom resolution, screening for airway/angioedema progression, repeat LFT monitoring, and licensed MedDRA coding verification).
"""


class ICSRDraftService:
    def __init__(self) -> None:
        self.client = genai.Client(
            vertexai=True,
            project=settings.GCP_PROJECT_ID,
            location=settings.GEMINI_LOCATION,
        )
        self.model = settings.GEMINI_MODEL

    @staticmethod
    def _verify_narrative_grounding(
        narrative: str,
        drug_brand: Optional[str],
        batch_number: Optional[str],
    ) -> List[str]:
        """Deterministic Python check confirming key traceable identifiers appear in the drafted narrative."""
        warnings: List[str] = []
        norm_narrative = narrative.lower()

        if drug_brand and drug_brand.lower() not in norm_narrative:
            warnings.append(f"Suspected drug brand '{drug_brand}' not found verbatim in drafted narrative.")
        if batch_number and batch_number.lower() not in norm_narrative:
            warnings.append(f"Batch number '{batch_number}' not found verbatim in drafted narrative.")

        return warnings

    def generate_icsr_assessment(self, patient_id: str) -> ICSRMasterAssessmentResponse:
        """Assemble deterministic E2B(R3) sections + scoped AI narrative into master assessment.json."""
        triangulated = triangulation_service.get_saved_triangulation(patient_id)
        history = gemini_extraction_service.get_saved_medical_history(patient_id)
        audio = gemini_extraction_service.get_saved_audio_description(patient_id)
        naranjo = naranjo_assessment_service.get_saved_naranjo(patient_id)
        triage = clinical_triage_service.get_saved_triage(patient_id)

        summary = triangulated.consolidated_summary
        abnormal_labs_dicts = [lab.model_dump() for lab in history.extracted_data.abnormal_labs]
        safety_flags_dicts = [flag.model_dump() for flag in triangulated.clinical_safety_flags]

        evidence_bundle = {
            "patient_id": patient_id,
            "consolidated_summary": summary.model_dump(),
            "comorbidities": history.extracted_data.comorbidities,
            "abnormal_labs": abnormal_labs_dicts,
            "outcome_or_recovery_status": audio.extracted_data.outcome_or_recovery_status,
            "clinical_safety_flags": safety_flags_dicts,
            "naranjo_summary": {
                "total_score": naranjo.naranjo_assessment.total_score,
                "category": naranjo.naranjo_assessment.category,
            },
            "who_umc_summary": {
                "category": triage.who_umc_assessment.category,
                "rationale": triage.who_umc_assessment.rationale,
            },
            "seriousness_summary": {
                "is_serious": triage.seriousness_assessment.is_serious,
                "ich_e2a_criteria_met": triage.seriousness_assessment.ich_e2a_criteria_met,
                "urgency_level": triage.seriousness_assessment.urgency_level,
            },
        }

        # Checkpoint 3: Screen consolidated case bundle via Model Armor before Gemini ICSR narrative drafting
        screen_structured_payload(
            payload=evidence_bundle,
            context=f"icsr_input_{patient_id}",
            block_on_match=True,
        )

        prompt = (
            "Draft the ICH E2B(R3) Section H.1 case narrative, Section E adverse event terms, "
            "targeted follow-up questions, and safety physician action items strictly from this verified case bundle:\n\n"
            f"{json.dumps(evidence_bundle, indent=2)}"
        )

        logger.info("icsr_draft_started", patient_id=patient_id, model=self.model)

        try:
            response = self.client.models.generate_content(
                model=self.model,
                contents=[prompt],
                config=types.GenerateContentConfig(
                    system_instruction=ICSR_SYSTEM_INSTRUCTION,
                    response_mime_type="application/json",
                    response_schema=ICSRDraftLLMOutput,
                    temperature=0.0,
                ),
            )

            if not response.text:
                raise AppException(
                    message="Gemini returned an empty response during ICSR narrative drafting.",
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    error_code="EMPTY_GEMINI_RESPONSE",
                )

            llm_output = ICSRDraftLLMOutput.model_validate_json(response.text)

        except AppException:
            raise
        except APIError as exc:
            logger.error("icsr_draft_api_error", patient_id=patient_id, error=str(exc))
            raise AppException(
                message=f"Vertex AI Gemini failed during ICSR drafting: {exc.message}",
                status_code=status.HTTP_502_BAD_GATEWAY,
                error_code="VERTEX_GEMINI_ERROR",
            )
        except Exception as exc:
            logger.error("icsr_draft_parse_error", patient_id=patient_id, error=str(exc))
            raise AppException(
                message="Failed to parse structured ICSR draft output.",
                status_code=status.HTTP_502_BAD_GATEWAY,
                error_code="ICSR_PARSE_ERROR",
            )

        tagged_terms = [
            DraftAdverseEventTerm(
                patient_reported_term=t.patient_reported_term,
                suggested_preferred_term=t.suggested_preferred_term,
                suggested_system_organ_class=t.suggested_system_organ_class,
                coding_status="DRAFT_PENDING_LICENSED_MEDDRA_VERIFICATION",
            )
            for t in llm_output.adverse_event_terms
        ]

        narrative_warnings = self._verify_narrative_grounding(
            narrative=llm_output.case_narrative,
            drug_brand=summary.suspected_drug_brand,
            batch_number=summary.batch_number,
        )

        # Checkpoint 4: Screen Gemini-generated Section H.1 narrative and action items before saving to GCS
        icsr_output_text = "\n".join(
            [
                llm_output.case_narrative,
                *llm_output.recommended_follow_up_questions,
                *llm_output.reviewer_action_items,
            ]
        )
        screen_model_output(
            text=icsr_output_text,
            context=f"icsr_output_{patient_id}",
            block_on_match=True,
        )

        timeline_hint = (
            "EXPEDITED_15_DAY_REVIEW_CANDIDATE"
            if triage.seriousness_assessment.is_serious
            else "ROUTINE_PERIODIC_REVIEW_CANDIDATE"
        )

        result = ICSRMasterAssessmentResponse(
            patient_id=patient_id,
            model_used=self.model,
            assessed_at=datetime.now(timezone.utc),
            requires_human_review=True,
            reporting_timeline_hint=timeline_hint,
            triangulation_status=triangulated.overall_verification_status,
            source_artifacts={
                "extraction": triangulated.extracted_gcs_uri,
                "naranjo_assessment": naranjo.assessment_gcs_uri,
                "clinical_triage": triage.assessment_gcs_uri,
            },
            assessment_gcs_uri=f"gs://{settings.GCS_BUCKET_NAME}/extracted-data/{patient_id}/assessment.json",
            clinical_safety_flags=safety_flags_dicts,
            naranjo_assessment=naranjo.naranjo_assessment,
            who_umc_assessment=triage.who_umc_assessment,
            seriousness_assessment=triage.seriousness_assessment,
            e2b_section_d_patient=E2BPatientSection(
                patient_id=patient_id,
                age=summary.patient_age,
                sex=summary.patient_sex,
                weight_kg=summary.weight_kg,
                comorbidities=history.extracted_data.comorbidities,
                known_allergies=summary.known_allergies,
            ),
            e2b_section_e_reactions=E2BReactionSection(
                reported_adverse_events=summary.reported_adverse_events,
                onset_timing=summary.onset_timing,
                outcome_or_recovery_status=audio.extracted_data.outcome_or_recovery_status,
                adverse_event_terms=tagged_terms,
            ),
            e2b_section_f_labs=E2BLabSection(abnormal_labs=abnormal_labs_dicts),
            e2b_section_g_drugs=E2BDrugSection(
                suspect_drug_brand=summary.suspected_drug_brand,
                active_ingredients=summary.active_ingredients,
                batch_number=summary.batch_number,
                expiry_date=summary.expiry_date,
                dosage_and_duration=summary.dosage_and_duration,
                indication=summary.indication,
                action_taken=summary.dechallenge_action,
                concomitant_medications=summary.concomitant_medications,
            ),
            e2b_section_h_narrative=E2BNarrativeSection(
                case_narrative=llm_output.case_narrative,
                narrative_verification_warnings=narrative_warnings,
                recommended_follow_up_questions=llm_output.recommended_follow_up_questions,
                reviewer_action_items=llm_output.reviewer_action_items,
            ),
        )

        result.assessment_gcs_uri = gcs_service.save_extraction_artifact(
            patient_id=patient_id,
            artifact_name="assessment",
            json_content=result.model_dump_json(indent=2),
        )

        logger.info(
            "icsr_master_assessment_completed",
            patient_id=patient_id,
            reporting_timeline_hint=timeline_hint,
            narrative_warnings_count=len(narrative_warnings),
        )
        return result

    def get_saved_icsr_assessment(self, patient_id: str) -> ICSRMasterAssessmentResponse:
        raw_json = gcs_service.get_extraction_artifact(patient_id=patient_id, artifact_name="assessment")
        return ICSRMasterAssessmentResponse.model_validate_json(raw_json)

    def run_full_assessment_pipeline(self, patient_id: str) -> ICSRMasterAssessmentResponse:
        """One-click Sprint 5 orchestrator: Naranjo (1/3) -> WHO-UMC/ICH E2A Triage (2/3) -> ICSR Draft (3/3)."""
        naranjo_assessment_service.evaluate_naranjo(patient_id)
        clinical_triage_service.run_clinical_triage(patient_id)
        return self.generate_icsr_assessment(patient_id)


icsr_draft_service = ICSRDraftService()