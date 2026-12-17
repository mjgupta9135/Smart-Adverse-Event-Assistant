import logging

from app.services import firestore_service
from app.services.icsr_service import icsr_draft_service
from app.services.triangulation_service import triangulation_service

logger = logging.getLogger(__name__)


def run_automated_case_pipeline(
    patient_id: str,
    actor_uid: str,
    actor_role: str,
) -> None:
    """
    Background orchestrator triggered automatically after a patient uploads all 4 documents:
      1. Marks case as PROCESSING in Firestore
      2. Runs 4-document Gemini extraction + 4-way triangulation -> saves processed_data
      3. Runs Naranjo + Triage + ICSR draft generation -> saves report_draft & marks READY_FOR_REVIEW
    """
    try:
        logger.info("auto_pipeline_started patient_id=%s", patient_id)
        firestore_service.update_case_processing_data(
            patient_id=patient_id,
            status="PROCESSING",
        )

        # Stage 1: Extraction + Triangulation
        extraction_result = triangulation_service.run_full_extraction_pipeline(
            patient_id=patient_id
        )
        extraction_payload = (
            extraction_result.model_dump()
            if hasattr(extraction_result, "model_dump")
            else dict(extraction_result)
        )
        firestore_service.update_case_processing_data(
            patient_id=patient_id,
            status="PROCESSING",
            processed_data=extraction_payload,
        )

        # Stage 2: Naranjo + Triage + ICSR Draft
        assessment_result = icsr_draft_service.run_full_assessment_pipeline(
            patient_id=patient_id
        )
        assessment_payload = (
            assessment_result.model_dump()
            if hasattr(assessment_result, "model_dump")
            else dict(assessment_result)
        )
        firestore_service.update_case_processing_data(
            patient_id=patient_id,
            status="READY_FOR_REVIEW",
            report_draft=assessment_payload,
        )

        firestore_service.write_audit_log(
            actor_uid=actor_uid,
            actor_role=actor_role,
            action="AUTO_PIPELINE_COMPLETED",
            resource_id=patient_id,
            metadata={"status": "READY_FOR_REVIEW"},
        )
        logger.info("auto_pipeline_completed patient_id=%s", patient_id)

    except Exception as exc:
        logger.exception("auto_pipeline_failed patient_id=%s error=%s", patient_id, exc)
        try:
            firestore_service.update_case_status(patient_id=patient_id, status="FAILED")
        except Exception:
            logger.exception("failed_to_set_case_status_FAILED patient_id=%s", patient_id)
        firestore_service.write_audit_log(
            actor_uid=actor_uid,
            actor_role=actor_role,
            action="AUTO_PIPELINE_FAILED",
            resource_id=patient_id,
            metadata={"error": str(exc)},
        )
