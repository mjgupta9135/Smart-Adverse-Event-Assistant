from datetime import datetime
from typing import List, Literal, Optional
from pydantic import BaseModel, Field
from typing import Any, Dict, List, Literal, Optional


# ==============================================================================
# Sprint 5 (1/3): Naranjo ADR Probability Scale
# ==============================================================================
class NaranjoQuestionInput(BaseModel):
    question_number: int = Field(..., ge=1, le=10, description="Official Naranjo question number (1 to 10)")
    answer: Literal["Yes", "No", "Do Not Know"] = Field(..., description="Strictly one of: Yes, No, Do Not Know")
    evidence_basis: str = Field(..., description="Short factual justification grounded strictly in the provided patient JSON")
    source_reference: str = Field(..., description="Which verified source supports this answer")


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


# ==============================================================================
# Sprint 5 (2/3): WHO-UMC Causality & ICH E2A Seriousness Triage
# ==============================================================================
ICHE2ACriterion = Literal[
    "Death",
    "Life-Threatening",
    "Hospitalization (Initial or Prolonged)",
    "Disability or Permanent Damage",
    "Congenital Anomaly / Birth Defect",
    "Medically Important Event",
]

WHOUMCCategory = Literal[
    "Certain",
    "Probable/Likely",
    "Possible",
    "Unlikely",
    "Conditional/Unclassified",
    "Unassessable/Unclassifiable",
]


class WHOUMCCriteriaBreakdown(BaseModel):
    temporal_relationship: str = Field(..., description="Assessment of time sequence between drug intake and reaction onset")
    alternative_causes_evaluation: str = Field(..., description="Assessment of whether comorbidities or concomitant meds explain the event")
    dechallenge_evaluation: str = Field(..., description="Status of drug withdrawal and whether recovery is documented")
    rechallenge_or_prior_exposure: str = Field(..., description="Rechallenge status and any documented prior class hypersensitivity")


class WHOUMCLLMInput(BaseModel):
    category: WHOUMCCategory
    criteria_breakdown: WHOUMCCriteriaBreakdown
    rationale: str = Field(..., description="Concise evidence-backed clinical rationale for the assigned WHO-UMC category")


class SeriousnessLLMInput(BaseModel):
    is_serious: bool = Field(..., description="True if at least one official ICH E2A seriousness criterion is met")
    ich_e2a_criteria_met: List[ICHE2ACriterion] = Field(
        default_factory=list,
        description="Official ICH E2A criteria met based strictly on documented facts; empty if non-serious",
    )
    urgency_level: Literal["URGENT", "HIGH", "STANDARD"]
    clinical_triage_note: str = Field(..., description="Actionable triage summary and immediate monitoring considerations for the safety reviewer")


class ClinicalTriageLLMOutput(BaseModel):
    who_umc_assessment: WHOUMCLLMInput
    seriousness_assessment: SeriousnessLLMInput


class WHOUMCAssessmentResult(BaseModel):
    category: WHOUMCCategory
    criteria_breakdown: WHOUMCCriteriaBreakdown
    rationale: str
    guardrail_overrides: List[str] = Field(default_factory=list)


class SeriousnessAssessmentResult(BaseModel):
    is_serious: bool
    ich_e2a_criteria_met: List[ICHE2ACriterion] = Field(default_factory=list)
    urgency_level: Literal["URGENT", "HIGH", "STANDARD"]
    clinical_triage_note: str
    guardrail_overrides: List[str] = Field(default_factory=list)


class ClinicalTriageResponse(BaseModel):
    status: str = "success"
    step: str = "Sprint 5 (2/3) - who_umc_and_ich_e2a_triage"
    patient_id: str
    model_used: str
    assessed_at: datetime
    requires_human_review: bool = True
    regulatory_disclaimer: str = (
        "AI-assisted WHO-UMC causality and ICH E2A seriousness triage draft for clinical decision support only. "
        "Regulatory seriousness and reporting timelines (e.g., 15-day expedited vs. periodic) must be confirmed by a qualified safety physician."
    )
    source_extraction_gcs_uri: str
    source_naranjo_gcs_uri: Optional[str] = None
    assessment_gcs_uri: str
    active_critical_flags_count: int
    who_umc_assessment: WHOUMCAssessmentResult
    seriousness_assessment: SeriousnessAssessmentResult


# ==============================================================================
# Sprint 5 (3/3): ICH E2B(R3)-Aligned ICSR Draft & Master Assessment
# ==============================================================================
class DraftAdverseEventTermInput(BaseModel):
    patient_reported_term: str = Field(..., description="Exact adverse symptom reported by the patient")
    suggested_preferred_term: str = Field(..., description="Standardized medical preferred term draft (no numeric MedDRA codes)")
    suggested_system_organ_class: str = Field(..., description="High-level organ system category draft")


class ICSRDraftLLMOutput(BaseModel):
    case_narrative: str = Field(
        ...,
        description="Chronological, objective, third-person ICH E2B(R3) Section H.1 case narrative citing exact verified drug brand, batch, dosage, onset, allergies, labs, and current dechallenge status",
    )
    adverse_event_terms: List[DraftAdverseEventTermInput] = Field(
        ...,
        description="Standardized medical term drafts mapped strictly from reported_adverse_events",
    )
    recommended_follow_up_questions: List[str] = Field(
        default_factory=list,
        description="Targeted clinical follow-up questions addressing only actual missing data gaps in this case",
    )
    reviewer_action_items: List[str] = Field(
        default_factory=list,
        description="Specific verification checks for the safety physician before regulatory sign-off",
    )


class DraftAdverseEventTerm(BaseModel):
    patient_reported_term: str
    suggested_preferred_term: str
    suggested_system_organ_class: str
    coding_status: str = "DRAFT_PENDING_LICENSED_MEDDRA_VERIFICATION"


class E2BPatientSection(BaseModel):
    patient_id: str
    age: Optional[str] = None
    sex: Optional[str] = None
    weight_kg: Optional[str] = None
    comorbidities: List[str] = Field(default_factory=list)
    known_allergies: List[str] = Field(default_factory=list)


class E2BReactionSection(BaseModel):
    reported_adverse_events: List[str] = Field(default_factory=list)
    onset_timing: Optional[str] = None
    outcome_or_recovery_status: Optional[str] = None
    adverse_event_terms: List[DraftAdverseEventTerm] = Field(default_factory=list)


class E2BLabSection(BaseModel):
    abnormal_labs: List[Dict[str, Any]] = Field(default_factory=list)


class E2BDrugSection(BaseModel):
    suspect_drug_brand: Optional[str] = None
    active_ingredients: List[str] = Field(default_factory=list)
    batch_number: Optional[str] = None
    expiry_date: Optional[str] = None
    dosage_and_duration: Optional[str] = None
    indication: Optional[str] = None
    action_taken: Optional[str] = None
    concomitant_medications: List[str] = Field(default_factory=list)


class E2BNarrativeSection(BaseModel):
    case_narrative: str
    narrative_verification_warnings: List[str] = Field(default_factory=list)
    recommended_follow_up_questions: List[str] = Field(default_factory=list)
    reviewer_action_items: List[str] = Field(default_factory=list)


class ICSRMasterAssessmentResponse(BaseModel):
    status: str = "success"
    step: str = "Sprint 5 (3/3) - ich_e2b_icsr_master_assessment"
    patient_id: str
    model_used: str
    assessed_at: datetime
    requires_human_review: bool = True
    reporting_timeline_hint: Literal[
        "EXPEDITED_15_DAY_REVIEW_CANDIDATE",
        "ROUTINE_PERIODIC_REVIEW_CANDIDATE",
    ]
    regulatory_disclaimer: str = (
        "AI-assisted ICH E2B(R3)-aligned ICSR draft for clinical decision support only. "
        "Causality, seriousness, MedDRA coding, and regulatory submission require verification and sign-off by a qualified safety physician."
    )
    triangulation_status: str
    source_artifacts: Dict[str, str]
    assessment_gcs_uri: str
    clinical_safety_flags: List[Dict[str, Any]] = Field(default_factory=list)
    naranjo_assessment: NaranjoAssessmentResult
    who_umc_assessment: WHOUMCAssessmentResult
    seriousness_assessment: SeriousnessAssessmentResult
    e2b_section_d_patient: E2BPatientSection
    e2b_section_e_reactions: E2BReactionSection
    e2b_section_f_labs: E2BLabSection
    e2b_section_g_drugs: E2BDrugSection
    e2b_section_h_narrative: E2BNarrativeSection