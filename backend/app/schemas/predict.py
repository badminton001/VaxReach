"""Request and response models of the prediction API."""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, create_model

Label = Literal["unlikely_to_vaccinate", "likely_to_vaccinate"]
RiskTier = Literal["high_priority", "medium_priority", "low_priority"]
AnswerValue = int | str | None


def build_request_model(
    feature_specs: list[dict[str, Any]], example: dict[str, Any]
) -> type[BaseModel]:
    """Build the questionnaire model from the model's own feature specification.

    Every field is optional (``null`` or absent = not answered) and restricted to
    the legal answers of its question. Unknown fields are rejected rather than
    silently dropped, because a misspelt field name would otherwise change the
    prediction without anyone noticing.
    """
    fields: dict[str, Any] = {}
    for spec in feature_specs:
        values = tuple(v["value"] for v in spec["values"])
        choices = "; ".join(
            f"{v['value']} = {v['label']}" if v["value"] != v["label"] else str(v["value"])
            for v in spec["values"]
        )
        fields[spec["name"]] = (
            Literal[values] | None,
            Field(None, description=f"{spec['question']}. Allowed: {choices}."),
        )
    return create_model(
        "PredictRequest",
        __config__=ConfigDict(
            extra="forbid",
            title="PredictRequest",
            json_schema_extra={"example": example},
        ),
        __doc__=(
            "A resident's questionnaire. All fields are optional, but at least one of the "
            "questions outreach can act on (the three opinion questions, the doctor's "
            "recommendation, health insurance) must be answered."
        ),
        **fields,
    )


class Factor(BaseModel):
    feature: str = Field(..., description="Question (or explanation group) name.")
    label: str = Field(..., description="Question wording.")
    value: AnswerValue = Field(None, description="The resident's answer; null if unanswered.")
    contribution: float = Field(
        ...,
        description="TreeSHAP contribution in log-odds. Negative lowers the probability of "
        "vaccinating. Not percentage points.",
    )
    direction: Literal["increases", "decreases"]
    actionable: bool = Field(..., description="True if outreach can act on this question.")
    barrier_code: str | None = Field(None, description="Barrier this answer maps to, if any.")


class BarrierDetail(BaseModel):
    code: str
    label: str
    question: str | None = Field(None, description="Question behind the barrier.")
    value: AnswerValue = Field(
        None, description="The resident's answer; wording should follow its strength."
    )
    contribution: float | None = Field(None, description="Log-odds contribution (negative).")


class Persona(BaseModel):
    id: int
    name: str
    description: str
    outreach_tone: str
    primary_barrier: str


class PredictResponse(BaseModel):
    prediction_id: str | None = Field(
        None, description="ID of the stored record; null if it could not be saved."
    )
    probability: float = Field(..., description="Probability of getting the seasonal flu vaccine.")
    label: Label = Field(..., description="unlikely_to_vaccinate when probability < threshold.")
    risk_tier: RiskTier = Field(..., description="Outreach priority derived from probability.")
    threshold: float
    top_factors: list[Factor] = Field(..., description="The five largest contributions.")
    barriers: list[str] = Field(
        ...,
        description="Barrier codes, most important first. Present for likely vaccinators too: "
        "whether outreach is needed follows from label and risk_tier, not from this list.",
    )
    barrier_details: list[BarrierDetail]
    persona: Persona | None = Field(
        None, description="Attitude persona; null when too few opinion questions were answered."
    )
    input_completeness: float = Field(..., description="Answered questions divided by 26.")
    warnings: list[str] = Field(
        default_factory=list,
        description=(
            "Codes: low_completeness, key_question_unanswered, persona_unavailable, not_saved."
        ),
    )
    base_value: float = Field(
        ..., description="Model's average log-odds; base_value + all contributions = logit(p)."
    )
    model_version: str

    model_config = ConfigDict(
        protected_namespaces=(),
        json_schema_extra={
            "example": {
                "prediction_id": "pred_5f2c9a1e7b3d4c08",
                "probability": 0.1086,
                "label": "unlikely_to_vaccinate",
                "risk_tier": "high_priority",
                "threshold": 0.6,
                "top_factors": [
                    {
                        "feature": "health_insurance",
                        "label": "Has health insurance",
                        "value": 0,
                        "contribution": -0.4427,
                        "direction": "decreases",
                        "actionable": True,
                        "barrier_code": "access_barrier",
                    }
                ],
                "barriers": [
                    "access_barrier",
                    "doubts_effectiveness",
                    "low_perceived_risk",
                    "no_doctor_recommendation",
                    "fears_side_effects",
                ],
                "barrier_details": [
                    {
                        "code": "access_barrier",
                        "label": "Cost or access barrier",
                        "question": "health_insurance",
                        "value": 0,
                        "contribution": -0.4427,
                    }
                ],
                "persona": {
                    "id": 2,
                    "name": "Worried but Wary",
                    "description": "Feels at risk from flu, takes precautions and believes the "
                    "vaccine works, but is worried about getting sick from the vaccine itself.",
                    "outreach_tone": "Acknowledge the concern; explain that the flu shot cannot "
                    "cause flu and what the common mild side effects are ...",
                    "primary_barrier": "fears_side_effects",
                },
                "input_completeness": 0.5385,
                "warnings": ["low_completeness"],
                "base_value": -0.1882,
                "model_version": "seasonal-lgbm-1.1.0",
            }
        },
    )


class BatchItem(BaseModel):
    """One resident of a work list: an ID chosen by the client and the answers."""

    id: str = Field(..., min_length=1, max_length=64, description="Client's ID for the row.")
    answers: dict[str, Any] = Field(
        ..., description="Questionnaire answers, validated like a POST /api/v1/predict body."
    )

    model_config = ConfigDict(extra="forbid")


class BatchRequest(BaseModel):
    items: list[BatchItem] = Field(..., min_length=1, max_length=200)
    include_explanations: bool = Field(
        False,
        description="Also return each row's explanation (threshold, persona, top factors, "
        "every barrier with its answer), as POST /api/v1/predict gives it. The Prioritise "
        "page uses it to open the workbench with the score already shown.",
    )

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "example": {
                "items": [
                    {"id": "P-003", "answers": {"opinion_seas_vacc_effective": 2,
                                                "doctor_recc_seasonal": 0}},
                    {"id": "row-2", "answers": {"opinion_seas_risk": 9}},
                ]
            }
        },
    )  # fmt: skip


class BatchExplanation(BaseModel):
    threshold: float
    top_factors: list[Factor]
    barrier_details: list[BarrierDetail]
    persona: Persona | None = None
    base_value: float


class BatchPrediction(BaseModel):
    probability: float
    label: str
    risk_tier: str
    barriers: list[str]
    primary_barrier: BarrierDetail | None = Field(
        None, description="The first barrier, with the answer behind it."
    )
    persona: str | None = Field(None, description="Persona name, if one applies.")
    input_completeness: float
    warnings: list[str] = Field(default_factory=list)
    explanation: BatchExplanation | None = Field(
        None, description="Only with include_explanations: what POST /api/v1/predict explains."
    )


class BatchError(BaseModel):
    code: str
    message: str
    details: list[dict[str, Any]] = Field(default_factory=list)


class BatchResult(BaseModel):
    id: str
    ok: bool
    prediction: BatchPrediction | None = None
    error: BatchError | None = None


class BatchResponse(BaseModel):
    model_version: str
    scored: int = Field(..., description="Rows scored.")
    failed: int = Field(..., description="Rows refused (see each row's error).")
    saved: bool = Field(False, description="Always false: work-list scores are not stored.")
    items: list[BatchResult] = Field(..., description="In the order of the request.")


class PredictionRecord(BaseModel):
    """A stored prediction: the request, the response and when it was made."""

    id: str
    created_at: str
    request_id: str | None = None
    profile_id: str | None = None
    answers: dict[str, AnswerValue]
    result: PredictResponse


class Profile(BaseModel):
    """A sample resident (an anonymous survey respondent, not a real person on file)."""

    id: str
    name: str
    summary: str
    answers: dict[str, AnswerValue]
    source: dict[str, Any] = Field(default_factory=dict)

    model_config = ConfigDict(extra="ignore")
