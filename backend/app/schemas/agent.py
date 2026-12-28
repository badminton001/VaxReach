"""Request and response models of the agent API and of the records it creates
(outreach plans, follow-up tasks, runs, conversations)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.kb import Citation
from app.schemas.predict import BarrierDetail, Factor, Persona

EXAMPLE_MESSAGE = (
    "Prepare an outreach plan for this resident and schedule a follow-up call for "
    "Nurse Lee next Monday."
)


class AgentChatRequest(BaseModel):
    """One request to the agent. Attach the resident either as a questionnaire
    (``profile``) or as a sample profile ID (``profile_id``), not both. Without
    either, the agent answers knowledge questions or asks for the resident."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [
                {"session_id": "sess_demo", "message": EXAMPLE_MESSAGE, "profile_id": "P-003"},
                {"message": "Can the flu shot give you the flu?"},
            ]
        },
    )

    session_id: str | None = Field(
        None,
        max_length=64,
        pattern=r"^[A-Za-z0-9_.:-]{1,64}$",
        description="Conversation to continue. Omit to start a new one (the response gives "
        "its ID).",
    )
    message: str = Field(..., min_length=1, max_length=4000, description="The request.")
    profile: dict[str, Any] | None = Field(
        None,
        description="A questionnaire: the same fields and values as POST /api/v1/predict, "
        "validated the same way.",
    )
    profile_id: str | None = Field(
        None, max_length=64, description="ID of a sample resident (GET /api/v1/profiles)."
    )

    @field_validator("message")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("The message is empty.")
        return value.strip()

    @model_validator(mode="after")
    def _one_resident(self) -> AgentChatRequest:
        if self.profile is not None and self.profile_id:
            raise ValueError("Give either profile or profile_id, not both.")
        return self


class TalkingPoint(BaseModel):
    barrier_code: str | None = Field(None, description="The barrier this point addresses.")
    text: str = Field(..., description="What to say, with [n] citations.")
    grounded: bool = Field(
        ..., description="Always true in a result: points without a valid citation are removed."
    )


class Action(BaseModel):
    type: str = Field(
        ...,
        description="save_outreach_plan, create_followup_task, create_pdf_brief, "
        "create_calendar_file, cancel_followup_task (a correction in the same "
        "conversation replaced the follow-up booked earlier: `id` is the cancelled task, "
        "`replaced_by` the new one), or supersede_outreach_plan (the earlier open plan "
        "was marked superseded: `id` is the earlier plan, `replaced_by` the new one).",
    )
    ok: bool
    id: str | None = Field(None, description="ID of the record written (or cancelled/superseded).")
    by: str | None = Field(
        None,
        description="model (called by the agent), fallback, or code "
        "(cancel_followup_task, supersede_outreach_plan).",
    )
    replaced_by: str | None = Field(
        None,
        description="cancel_followup_task / supersede_outreach_plan: the new record that "
        "replaces the earlier one.",
    )
    skipped: bool = Field(False, description="Not attempted or not applicable; see reason.")
    reason: str | None = None
    error: str | None = None
    url: str | None = Field(None, description="Download link of a generated file.")
    permanent: bool = Field(False, description="Not applicable to this plan; not retried.")


class FollowupTaskBrief(BaseModel):
    owner: str
    due_date: str
    description: str
    status: str


class GeneratedFile(BaseModel):
    kind: str = Field(..., description="pdf_brief or calendar.")
    file_id: str
    filename: str
    url: str = Field(..., description="GET this path to download the file.")
    size: int


class Records(BaseModel):
    prediction_id: str | None = None
    outreach_plan_id: str | None = None
    followup_task_id: str | None = None
    followup_task: FollowupTaskBrief | None = None
    files: list[GeneratedFile] = Field(default_factory=list)


class RiskAssessment(BaseModel):
    model_config = ConfigDict(protected_namespaces=())

    prediction_id: str | None = None
    profile_id: str | None = None
    probability: float
    label: str
    risk_tier: str
    threshold: float | None = None
    persona: Persona | None = None
    input_completeness: float | None = None
    warnings: list[str] = Field(default_factory=list)
    top_factors: list[Factor] = Field(default_factory=list)
    model_version: str | None = None


class AgentError(BaseModel):
    code: str
    message: str
    fatal: bool = False


class Validation(BaseModel):
    invalid_citations_removed: list[int] = Field(
        default_factory=list, description="Citation numbers the model wrote that matched no "
        "passage of this run (removed)."
    )  # fmt: skip
    ungrounded_points: int = Field(
        0, description="Talking points removed because no valid citation supported them."
    )
    sentences_removed: list[dict[str, str]] = Field(
        default_factory=list, description="Sentences removed by a content rule."
    )
    cited_passages: int = 0
    attempts: int = Field(0, description="Drafts written: 1, or 2 after a rewrite.")
    talking_points_dropped: int = Field(
        0, description="Points removed: outside an outreach plan, or beyond two on the short path."
    )
    problems_in_first_draft: list[str] = Field(default_factory=list)
    point_count_fixed: bool = Field(
        False,
        description="The answer gave a number of talking points different from the list; "
        "the number was removed.",
    )
    language_ok: bool | None = Field(
        None, description="Answer and points are in the reply language (English or Chinese)."
    )
    fewer_points_explained: bool = Field(
        False,
        description="The user asked for more talking points than the plan gives; the answer "
        "ends with one sentence saying why.",
    )


class AgentStats(BaseModel):
    llm_calls: int
    input_tokens: int = Field(0, description="Prompt tokens reported by the provider (all calls).")
    output_tokens: int = Field(0, description="Completion tokens reported by the provider.")
    tool_calls: int
    passages_retrieved: int
    duration_ms: int


class AgentResult(BaseModel):
    """The ``final`` payload."""

    run_id: str
    trace_id: str = Field(..., description="Same as run_id: GET /api/v1/agent/runs/{id}.")
    session_id: str
    status: Literal["completed", "degraded", "failed"] = Field(
        ...,
        description="degraded: finished, but a tool, the model or the database failed "
        "somewhere (see errors and actions). failed: stopped early.",
    )
    intent: str = Field(
        ...,
        description="outreach_plan, risk_assessment, knowledge_question, needs_information "
        "or out_of_scope.",
    )
    plan_summary: str | None = None
    answer: str = Field(..., description="The reply, with [n] citations.")
    risk_assessment: RiskAssessment | None = None
    barriers: list[BarrierDetail] = Field(default_factory=list)
    talking_points: list[TalkingPoint] = Field(default_factory=list)
    recommended_actions: list[str] = Field(default_factory=list)
    citations: list[Citation] = Field(default_factory=list)
    grounded: bool
    abstained: bool = Field(False, description="The knowledge base had no answer.")
    actions: list[Action] = Field(default_factory=list)
    records: Records
    validation: Validation | None = None
    fallbacks: list[str] = Field(
        default_factory=list, description="Steps the fixed sequence performed for the model."
    )
    errors: list[AgentError] = Field(default_factory=list)
    warnings: list[str] = Field(
        default_factory=list,
        description="conversation_not_saved, run_not_saved, history_unavailable.",
    )
    language: str | None = None
    disclaimer: str
    stats: AgentStats


# --- stored records -----------------------------------------------------------------


class OutreachPlan(BaseModel):
    model_config = ConfigDict(extra="allow")

    id: str
    created_at: str
    run_id: str
    session_id: str
    profile_id: str | None = None
    prediction_id: str | None = None
    probability: float | None = None
    risk_tier: str | None = None
    barriers: list[str] = Field(default_factory=list)
    contact_channel: str
    summary: str
    answer: str
    talking_points: list[TalkingPoint]
    recommended_actions: list[str]
    citations: list[Citation]
    status: str
    replaced_by: str | None = Field(
        None, description="ID of the newer plan when this plan was superseded by a correction."
    )
    updated_at: str | None = Field(None, description="Last status change; null if never changed.")
    status_history: list[TaskStatusChange] = Field(
        default_factory=list, description="Status changes after creation, oldest first."
    )


TaskStatus = Literal["open", "done", "cancelled"]
TASK_STATUSES: tuple[str, ...] = ("open", "done", "cancelled")


class TaskStatusChange(BaseModel):
    status: str
    at: str = Field(..., description="When the status was set (ISO 8601, UTC).")
    note: str | None = None


class FollowupTask(BaseModel):
    model_config = ConfigDict(extra="allow")

    id: str
    created_at: str
    run_id: str
    profile_id: str | None = None
    plan_id: str | None = None
    risk_tier: str | None = None
    owner: str
    due_date: str
    description: str
    status: str = Field(..., description="open (to do), done or cancelled.")
    updated_at: str | None = Field(None, description="Last status change; null if never changed.")
    status_history: list[TaskStatusChange] = Field(
        default_factory=list, description="Status changes after creation, oldest first."
    )


class TaskStatusUpdate(BaseModel):
    """Body of ``PATCH /api/v1/followup-tasks/{id}``."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={"examples": [{"status": "done", "note": "Vaccinated at a pharmacy."}]},
    )

    status: TaskStatus = Field(..., description="open (to do), done or cancelled.")
    note: str | None = Field(
        None, max_length=500, description="Optional reason, kept in the status history."
    )

    @field_validator("note")
    @classmethod
    def _strip(cls, value: str | None) -> str | None:
        value = (value or "").strip()
        return value or None


class AgentRunSummary(BaseModel):
    model_config = ConfigDict(extra="allow")

    id: str
    created_at: str
    session_id: str
    status: str
    intent: str
    duration_ms: int
    llm_calls: int
    tool_calls: int


class Conversation(BaseModel):
    model_config = ConfigDict(extra="allow")

    id: str
    created_at: str | None = None
    updated_at: str | None = None
    profile_id: str | None = None
    messages: list[dict[str, Any]]
