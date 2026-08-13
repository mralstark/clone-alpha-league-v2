from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import Field, model_validator

from app.schemas import CandidateParameters, StrictModel

PROTOCOL_VERSION = "alfa-agent-v2.1"

Industry = Literal["horeca", "beauty", "ecommerce"]


class AgentTask(StrEnum):
    PLAN = "PLAN"
    PROPOSE = "PROPOSE"
    CRITIQUE_AND_EXPLAIN = "CRITIQUE_AND_EXPLAIN"


class RecommendationType(StrEnum):
    GROWTH = "GROWTH"
    LEARNING_TEST = "LEARNING_TEST"


class GoalDirection(StrEnum):
    UP = "UP"
    DOWN = "DOWN"


class PlanGoal(StrictModel):
    metric_id: str = Field(min_length=2, max_length=80)
    direction: GoalDirection
    minimum_delta: float = Field(ge=-1, le=10)
    reason: str = Field(min_length=5, max_length=320)


class PlanConstraints(StrictModel):
    max_budget: float = Field(ge=0)
    max_loss: float = Field(ge=0)
    min_cash_reserve: float = Field(ge=0)
    max_duration_days: int = Field(ge=3, le=30)
    reversible_only: bool = True


class PlanOutput(StrictModel):
    protocol_version: Literal["alfa-agent-v2.1"] = PROTOCOL_VERSION
    task: Literal["PLAN"] = "PLAN"
    industry: Industry
    intent: str = Field(min_length=3, max_length=80)
    problem_summary: str = Field(min_length=10, max_length=500)
    goals: list[PlanGoal] = Field(min_length=1, max_length=3)
    constraints: PlanConstraints
    required_tools: list[str] = Field(min_length=6, max_length=6)
    missing_information: list[str] = Field(default_factory=list, max_length=5)


class CandidateProposal(StrictModel):
    action_id: str = Field(min_length=3, max_length=80)
    recommendation_type: RecommendationType
    parameters: CandidateParameters
    budget: float = Field(ge=0, le=10_000_000)
    duration_days: int = Field(ge=3, le=30)
    title: str = Field(min_length=5, max_length=120)
    hypothesis: str = Field(min_length=10, max_length=420)
    rationale: str = Field(min_length=10, max_length=700)
    evidence_ids: list[str] = Field(min_length=1, max_length=5)


class ProposeStatus(StrEnum):
    READY = "READY"
    NEEDS_DATA = "NEEDS_DATA"
    NO_CANDIDATES = "NO_CANDIDATES"


class ProposeOutput(StrictModel):
    protocol_version: Literal["alfa-agent-v2.1"] = PROTOCOL_VERSION
    task: Literal["PROPOSE"] = "PROPOSE"
    status: ProposeStatus
    candidates: list[CandidateProposal] = Field(default_factory=list, max_length=3)
    needs_clarification: bool = False
    clarifying_question: str | None = Field(default=None, min_length=5, max_length=240)

    @model_validator(mode="after")
    def validate_status(self) -> ProposeOutput:
        if self.status == ProposeStatus.READY:
            if not self.candidates or self.needs_clarification or self.clarifying_question:
                raise ValueError("READY requires candidates and no clarification")
        elif self.candidates:
            raise ValueError("Non-READY output cannot contain candidates")
        if self.needs_clarification != bool(self.clarifying_question):
            raise ValueError("clarification flag and question must agree")
        return self


class RejectedCandidate(StrictModel):
    action_id: str
    reason_codes: list[str] = Field(min_length=1, max_length=5)
    explanation: str = Field(min_length=10, max_length=420)


class CritiqueOutput(StrictModel):
    protocol_version: Literal["alfa-agent-v2.1"] = PROTOCOL_VERSION
    task: Literal["CRITIQUE_AND_EXPLAIN"] = "CRITIQUE_AND_EXPLAIN"
    selected_action_id: str | None
    recommendation_type: RecommendationType | None
    headline: str = Field(min_length=5, max_length=160)
    executive_summary: str = Field(min_length=10, max_length=700)
    why_this_option: list[str] = Field(min_length=1, max_length=5)
    caveats: list[str] = Field(default_factory=list, max_length=5)
    next_step: str = Field(min_length=5, max_length=420)
    rejected_candidates: list[RejectedCandidate] = Field(default_factory=list, max_length=5)


class AgentStepTrace(StrictModel):
    task: AgentTask
    provider: str
    status: Literal["OK", "FALLBACK", "NEEDS_DATA"]
    summary: str


MANDATORY_TOOLS = [
    "LOAD_BUSINESS_STATE",
    "RETRIEVE_EVIDENCE",
    "HARD_PRECHECK",
    "LOAD_BAYESIAN_PRIOR",
    "MONTE_CARLO",
    "RANK_CLIENT_VALUE",
]
