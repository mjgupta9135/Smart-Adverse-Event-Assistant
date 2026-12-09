from datetime import datetime
from typing import List, Literal
from pydantic import BaseModel, Field


class NaranjoQuestionInput(BaseModel):
    question_number: int = Field(..., ge=1, le=10, description="Official Naranjo question number (1 to 10)")
    answer: Literal["Yes", "No", "Do Not Know"] = Field(..., description="Strictly one of: Yes, No, Do Not Know")
    evidence_basis: str = Field(..., description="Short factual justification grounded strictly in the provided patient JSON")
    source_reference: str = Field(..., description="Which verified source supports this answer (e.g., medical_history, audio_description, triangulation_flags, not_documented)")


class NaranjoLLMOutput(BaseModel):
    naranjo_responses: List[NaranjoQuestionInput] = Field(..., min_length=10, max_length=10)


class NaranjoQuestionEvaluated(BaseModel):
    question_number: int
    question_text: str
    answer: Literal["Yes", "No", "Do Not Know"]
    score: int
    evidence_basis: str
    source_reference: str


class NaranjoAssessmentResult(BaseModel):
    total_score: int
    category: Literal["Definite", "Probable", "Possible", "Doubtful"]
    scoring_method: str = "deterministic_python_naranjo_matrix"
    guardrail_overrides: List[str] = Field(default_factory=list)
    items: List[NaranjoQuestionEvaluated]


class NaranjoAssessmentResponse(BaseModel):
    status: str = "success"
    step: str = "Sprint 5 (1/3) - naranjo_causality_scale"
    patient_id: str
    model_used: str
    assessed_at: datetime
    requires_human_review: bool = True
    regulatory_disclaimer: str = (
        "AI-assisted Naranjo causality draft for clinical decision support only. "
        "Final causality determination requires verification and sign-off by a qualified pharmacovigilance physician."
    )
    source_extraction_gcs_uri: str
    assessment_gcs_uri: str
    naranjo_assessment: NaranjoAssessmentResult
