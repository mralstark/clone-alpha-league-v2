from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DataSource(StrEnum):
    BANK = "BANK"
    MANUAL = "MANUAL"
    EXTERNAL = "EXTERNAL"
    SYNTHETIC = "SYNTHETIC"


class DecisionMode(StrEnum):
    GENERATE = "GENERATE"
    EVALUATE = "EVALUATE"


class FinalDecision(StrEnum):
    APPROVE = "APPROVE"
    BLOCK = "BLOCK"
    NEED_DATA = "NEED_DATA"
    NO_ACTION = "NO_ACTION"


class SprintId(StrEnum):
    MORNING_DISCOUNT = "MORNING_DISCOUNT"
    REPEAT_BONUS = "REPEAT_BONUS"
    MICRO_AD_TEST = "MICRO_AD_TEST"
    PRICE_CHANGE = "PRICE_CHANGE"
    OPENING_HOURS_CHANGE = "OPENING_HOURS_CHANGE"
    PRODUCT_BUNDLE = "PRODUCT_BUNDLE"
    WASTE_REDUCTION = "WASTE_REDUCTION"
    INVENTORY_REBALANCE = "INVENTORY_REBALANCE"
    NO_SHOW_PREVENTION = "NO_SHOW_PREVENTION"
    NO_ACTION = "NO_ACTION"
    REQUEST_DATA = "REQUEST_DATA"


class IntegrationStatus(StrEnum):
    MOCK = "MOCK"
    AVAILABLE = "AVAILABLE"


class ReadinessStatus(StrEnum):
    READY = "READY"
    LIMITED = "LIMITED"
    BLOCKED = "BLOCKED"


class ExperimentStatus(StrEnum):
    DRAFT = "DRAFT"
    PREPARING = "PREPARING"
    READY = "READY"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    STOPPED = "STOPPED"


class ExperimentTaskStatus(StrEnum):
    TODO = "TODO"
    DONE = "DONE"


class StoryType(StrEnum):
    INSIGHT = "INSIGHT"
    MISSION = "MISSION"
    OFFER = "OFFER"
    COLLABORATION = "COLLABORATION"
    EXPERIMENT = "EXPERIMENT"


class MetricValue(StrictModel):
    value: float | int | str | None
    source: DataSource
    observed_at: datetime
    confidence: float = Field(ge=0, le=1)
    is_missing: bool = False


class BusinessState(StrictModel):
    business_id: str
    business_name: str
    business_kind: str
    window_start: datetime
    window_end: datetime
    payment_volume: MetricValue
    revenue: MetricValue
    transaction_count: MetricValue
    average_ticket: MetricValue
    repeat_rate: MetricValue
    refund_rate: MetricValue
    gross_margin: MetricValue
    contribution_margin: MetricValue
    utilization: MetricValue
    cash_balance: MetricValue
    runway_days: MetricValue
    morning_utilization: MetricValue
    peer_gap: MetricValue
    data_coverage: MetricValue
    industry_metrics: dict[str, MetricValue] = Field(default_factory=dict)
    missing_fields: list[str]
    constraints: dict[str, float]


class WorkspaceMetric(StrictModel):
    metric_id: str
    label: str
    value: float | int | None
    format: Literal["currency", "percent", "number", "days", "ratio"]
    unit: str = ""
    source: DataSource
    confidence: float = Field(ge=0, le=1)
    description: str


class SliderParameter(StrictModel):
    parameter_id: str
    label: str
    group: Literal["action", "test", "assumptions", "risk", "live"]
    minimum: float
    maximum: float
    step: float
    default: float
    current: float
    unit: str
    format: Literal["number", "money", "signed", "percent"]
    read_only: bool = False
    aliases: list[str] = Field(default_factory=list)


class ParameterGroup(StrictModel):
    group_id: Literal["action", "test", "assumptions", "risk", "live"]
    title: str
    description: str
    collapsed_by_default: bool = False


class ScenarioOption(StrictModel):
    scenario_id: str
    label: str
    description: str
    field_ids: list[str]
    suggested_prompt: str


class LeagueMission(StrictModel):
    mission_id: str
    title: str
    description: str
    current: float
    target: float
    format: Literal["currency", "percent", "number"]
    reward_points: int
    status: Literal["IN_PROGRESS", "COMPLETED"]
    emoji: str
    palette: str


class LeaderboardEntry(StrictModel):
    rank: int
    name: str
    business_label: str
    points: int
    trend: Literal["UP", "DOWN", "SAME"]
    is_current: bool = False


class IndustryWorkspaceResponse(StrictModel):
    business_id: str
    business_name: str
    business_kind: str
    industry_label: str
    industry_short_label: str
    metrics: list[WorkspaceMetric]
    parameter_groups: list[ParameterGroup]
    parameters: list[SliderParameter]
    scenarios: list[ScenarioOption]
    missions: list[LeagueMission]
    leaderboard: list[LeaderboardEntry]


class DecisionOverrides(StrictModel):
    max_budget: float | None = Field(default=None, ge=0)
    max_loss: float | None = Field(default=None, ge=0)
    min_cash_reserve: float | None = Field(default=None, ge=0)


class ModelingAssumptions(StrictModel):
    """User-controlled assumptions that materially change the simulation."""

    test_group_pct: float = Field(default=30, ge=10, le=50)
    control_group_pct: float = Field(default=70, ge=10, le=90)
    minimum_effect_pct: float = Field(default=3, ge=1, le=30)
    demand_shift_pct: float = Field(default=0, ge=-30, le=30)
    cost_shift_pct: float = Field(default=0, ge=-20, le=30)
    capacity_buffer_pct: float = Field(default=0, ge=0, le=40)

    @model_validator(mode="after")
    def validate_audience_split(self) -> ModelingAssumptions:
        if self.test_group_pct + self.control_group_pct > 100:
            raise ValueError("Сумма тестовой и контрольной групп не может превышать 100%")
        return self


class ConversationTurn(StrictModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=1_000)


class DecisionCreate(StrictModel):
    business_id: str
    mode: DecisionMode
    request: str = Field(min_length=3, max_length=2_000)
    overrides: DecisionOverrides = Field(default_factory=DecisionOverrides)
    modeling_assumptions: ModelingAssumptions = Field(default_factory=ModelingAssumptions)
    conversation_context: list[ConversationTurn] = Field(default_factory=list, max_length=6)
    seed: int = Field(default=42, ge=0, le=2_147_483_647)


class CandidateParameters(StrictModel):
    discount_pct: float | None = Field(default=None, ge=-50, le=95)
    bonus_pct: float | None = Field(default=None, ge=0, le=50)
    ad_budget: float | None = Field(default=None, ge=0)
    price_change_pct: float | None = Field(default=None, ge=-50, le=100)
    opening_hour: int | None = Field(default=None, ge=0, le=23)
    closing_hour: int | None = Field(default=None, ge=0, le=23)
    bundle_discount_pct: float | None = Field(default=None, ge=0, le=50)
    production_reduction_pct: float | None = Field(default=None, ge=0, le=50)
    inventory_discount_pct: float | None = Field(default=None, ge=0, le=50)
    stock_age_days: int | None = Field(default=None, ge=1, le=365)
    reminder_hours: int | None = Field(default=None, ge=1, le=168)
    prepayment_pct: float | None = Field(default=None, ge=0, le=100)
    target_hours: list[int] = Field(default_factory=list)


class CandidateSpec(StrictModel):
    sprint_id: SprintId
    title: str
    hypothesis: str
    parameters: CandidateParameters
    budget: float = Field(ge=0)
    duration_days: int = Field(ge=1, le=180)
    target_metric: str
    target_delta: float
    required_data: list[str]
    stop_conditions: list[str]
    recommended_product_ids: list[str]
    reversible: bool = True


class DistributionSpec(StrictModel):
    metric: str
    distribution: Literal["triangular", "uniform", "beta"]
    minimum: float
    mode: float | None = None
    maximum: float
    direction: Literal["UP", "DOWN", "MIXED"]
    dependency: str | None = None

    @model_validator(mode="after")
    def validate_bounds(self) -> DistributionSpec:
        if self.minimum > self.maximum:
            raise ValueError("minimum cannot exceed maximum")
        if self.distribution == "triangular" and (
            self.mode is None or not self.minimum <= self.mode <= self.maximum
        ):
            raise ValueError("triangular mode must be inside bounds")
        return self


class BayesianEffect(StrictModel):
    business_kind: str
    sprint_id: SprintId
    metric: str
    prior_mean: float
    posterior_mean: float
    posterior_std: float = Field(ge=0)
    observation_count: int = Field(ge=0)
    model_version: str


class WorldModelOutput(StrictModel):
    effects: list[DistributionSpec]
    assumptions: list[str]
    confidence: float = Field(ge=0, le=1)
    low_confidence_reasons: list[str] = Field(default_factory=list)
    provider: str
    version: str
    fallback_used: bool = False
    bayesian_updates: list[BayesianEffect] = Field(default_factory=list)


class SimulationResult(StrictModel):
    success_probability: float = Field(ge=0, le=1)
    expected_revenue_delta: float
    expected_profit_delta: float
    p10: float
    p50: float
    p90: float
    cvar10_loss: float = Field(ge=0)
    max_observed_loss: float = Field(ge=0)
    worst_case_loss: float = Field(ge=0)
    cash_gap_probability: float = Field(ge=0, le=1)
    cash_reserve_breach_probability: float = Field(ge=0, le=1)
    capacity_overflow_probability: float = Field(ge=0, le=1)
    uncertainty_score: float = Field(ge=0, le=1)
    runs: int
    seed: int
    simulator_version: str


class BankEffect(StrictModel):
    incremental_payment_volume: float
    incremental_transaction_count: float
    estimated_fee_revenue: float
    connected_product_count: int
    estimated_service_cost: float
    net_bank_effect: float
    assumptions: list[str]


class ProductAction(StrictModel):
    product_id: str
    product_name: str
    action: str
    integration_status: IntegrationStatus
    requires_confirmation: bool


class ProductInfo(StrictModel):
    product_id: str
    name: str
    description: str
    integration_status: IntegrationStatus
    actions: list[str]
    requires_confirmation: bool


class KnowledgeEvidence(StrictModel):
    document_id: str
    title: str
    excerpt: str
    source_name: str
    source_type: str
    sprint_id: SprintId | None = None
    relevance_score: float = Field(ge=0, le=1)
    confidence: float = Field(ge=0, le=1)


class DecisionTrace(StrictModel):
    facts_used: list[str]
    missing_data: list[str]
    rules_fired: list[str]
    assumptions: list[str]
    numeric_forecasts: list[str]
    risk_flags: list[str]
    decision_reasons: list[str]
    model_versions: dict[str, str]
    retrieved_evidence: list[KnowledgeEvidence] = Field(default_factory=list)
    agent_steps: list[dict[str, str]] = Field(default_factory=list)
    agent_plan: dict[str, Any] = Field(default_factory=dict)
    agent_explanation: dict[str, Any] = Field(default_factory=dict)
    clarifying_question: str | None = None
    contract_hash: str = ""


class DecisionCard(StrictModel):
    candidate_id: str
    sprint_id: SprintId
    name: str
    decision: FinalDecision
    budget: float
    duration_days: int
    kpi_success_probability: float
    p10: float
    p50: float
    p90: float
    expected_financial_effect: float
    cvar10_loss: float = Field(ge=0)
    worst_case_loss: float
    risks: list[str]
    facts: list[str]
    assumptions: list[str]
    stop_conditions: list[str]
    recommended_products: list[ProductAction]
    requires_confirmation: bool
    bank_effect: BankEffect
    rank_score: float
    simulation: SimulationResult
    evidence: list[KnowledgeEvidence] = Field(default_factory=list)
    bayesian_updates: list[BayesianEffect] = Field(default_factory=list)


class DataReadinessCheck(StrictModel):
    metric_id: str
    label: str
    status: Literal["READY", "ESTIMATED", "MISSING"]
    source: DataSource | None = None
    confidence: float = Field(default=0, ge=0, le=1)
    observed_at: datetime | None = None
    explanation: str


class DataCollectionTask(StrictModel):
    task_id: str
    title: str
    instruction: str
    required: bool = True


class DataReadiness(StrictModel):
    status: ReadinessStatus
    coverage: float = Field(ge=0, le=1)
    window_label: str
    summary: str
    checks: list[DataReadinessCheck]
    required_actions: list[DataCollectionTask] = Field(default_factory=list)


class ActionPlanStep(StrictModel):
    step_id: str
    title: str
    instruction: str
    due_day: int = Field(ge=0)
    estimated_cost: float = Field(ge=0)
    responsible: str
    required: bool = True


class ExperimentMetricField(StrictModel):
    metric_id: str
    label: str
    unit: str
    role: Literal["PRIMARY", "GUARDRAIL", "ECONOMIC"]
    required: bool = True


class ExperimentProtocol(StrictModel):
    hypothesis: str
    duration_days: int = Field(ge=1, le=180)
    budget: float = Field(ge=0)
    primary_metric_id: str
    primary_metric_label: str
    baseline_display: str
    success_criterion: str
    test_group: str
    control_group: str
    guardrails: list[str]
    stop_conditions: list[str]
    result_fields: list[ExperimentMetricField]


class DecisionRecommendation(StrictModel):
    candidate_id: str
    recommendation_type: Literal["GROWTH", "LEARNING_TEST"] = "GROWTH"
    headline: str
    executive_summary: str
    why_this_option: list[str]
    expected_effect: float
    success_probability: float = Field(ge=0, le=1)
    cvar10_loss: float = Field(ge=0)
    worst_case_loss: float = Field(ge=0)
    budget: float = Field(ge=0)
    duration_days: int = Field(ge=1)
    payback_label: str
    action_plan: list[ActionPlanStep]
    protocol: ExperimentProtocol
    alternative_candidate_ids: list[str] = Field(default_factory=list)
    caveats: list[str] = Field(default_factory=list)
    next_step: str = ""


class BlockedCandidate(StrictModel):
    candidate_id: str
    sprint_id: SprintId
    name: str
    decision: FinalDecision
    reasons: list[str]


class DecisionResponse(StrictModel):
    decision_id: str
    business_state: BusinessState
    problem_summary: str
    best_candidates: list[DecisionCard]
    blocked_candidates: list[BlockedCandidate]
    decision_trace: DecisionTrace
    bank_effect: BankEffect | None
    model_versions: dict[str, str]
    readiness: DataReadiness
    recommendation: DecisionRecommendation | None = None
    clarifying_question: str | None = None


class AgentStatus(StrictModel):
    protocol_version: str
    action_schema_version: str
    contract_hash: str
    provider: str
    ready: bool
    release_status: str
    base_model: str
    base_model_revision: str
    adapter_path: str
    detail: str


class ResimulateRequest(StrictModel):
    parameters: CandidateParameters | None = None
    budget: float | None = Field(default=None, ge=0)
    duration_days: int | None = Field(default=None, ge=1, le=180)
    seed: int | None = Field(default=None, ge=0, le=2_147_483_647)


class ResimulateResponse(StrictModel):
    candidate_id: str
    decision: FinalDecision
    reasons: list[str]
    card: DecisionCard | None
    simulation: SimulationResult | None


class ExperimentCreate(StrictModel):
    candidate_id: str
    confirmed: bool


class ExperimentOutcomeCreate(StrictModel):
    actual_revenue_delta: float | None = None
    actual_profit_delta: float | None = None
    actual_target_delta: float | None = Field(default=None, ge=-1, le=10)
    baseline_metrics: dict[str, float] = Field(default_factory=dict)
    test_metrics: dict[str, float] = Field(default_factory=dict)
    control_metrics: dict[str, float] = Field(default_factory=dict)
    additional_costs: float = Field(default=0, ge=0)
    external_events: str | None = Field(default=None, max_length=2_000)
    data_source: Literal["BANK", "CRM", "MANUAL", "MIXED"] = "MANUAL"
    stopped_early: bool = False
    notes: str | None = Field(default=None, max_length=2_000)
    state_after: dict[str, Any] | None = None

    @model_validator(mode="after")
    def require_result_data(self) -> ExperimentOutcomeCreate:
        if self.actual_profit_delta is None and not self.test_metrics:
            raise ValueError("Передайте actual_profit_delta или показатели тестовой группы")
        return self


class ExperimentTask(StrictModel):
    task_id: str
    title: str
    instruction: str
    due_day: int = Field(ge=0)
    estimated_cost: float = Field(ge=0)
    responsible: str
    required: bool = True
    status: ExperimentTaskStatus = ExperimentTaskStatus.TODO
    completed_at: datetime | None = None


class ExperimentTaskUpdate(StrictModel):
    completed: bool


class ExperimentConclusion(StrictModel):
    verdict: Literal["SCALE", "ITERATE", "CONTINUE", "STOP"]
    headline: str
    explanation: str
    economic_effect: float
    primary_metric_effect: float | None = None
    next_actions: list[str]


class ExperimentResponse(StrictModel):
    experiment_id: str
    candidate_id: str
    business_id: str
    status: str
    state_before: dict[str, Any]
    action: dict[str, Any]
    forecast: dict[str, Any]
    execution_plan: list[ExperimentTask]
    product_actions: list[ProductAction]
    protocol: ExperimentProtocol
    outcome_schema: list[ExperimentMetricField]
    model_versions: dict[str, Any]
    actual_outcome: dict[str, Any] | None = None
    reward: float | None = None
    bayesian_update: BayesianEffect | None = None
    conclusion: ExperimentConclusion | None = None
    started_at: datetime
    launched_at: datetime | None = None
    stopped_at: datetime | None = None


class BusinessRegistration(StrictModel):
    entity_type: Literal["IP", "OOO"]
    inn: str = Field(pattern=r"^\d{10}(?:\d{2})?$")
    company_name: str = Field(min_length=2, max_length=255)
    phone: str = Field(min_length=10, max_length=32)
    niche: Literal["horeca", "ecommerce", "beauty"]

    @model_validator(mode="after")
    def validate_inn_length(self) -> BusinessRegistration:
        required = 12 if self.entity_type == "IP" else 10
        if len(self.inn) != required:
            raise ValueError(f"Для {self.entity_type} ИНН должен содержать {required} цифр")
        return self


class BusinessRegistrationResponse(StrictModel):
    business_id: str
    created: bool
    business_state: BusinessState


class KnowledgeSearchResponse(StrictModel):
    query: str
    business_kind: str
    items: list[KnowledgeEvidence]


class StoryCreate(StrictModel):
    title: str = Field(min_length=3, max_length=120)
    body: str = Field(min_length=10, max_length=1_000)
    offer: str = Field(min_length=3, max_length=500)
    looking_for: str = Field(min_length=3, max_length=500)
    target_kinds: list[Literal["horeca", "ecommerce", "beauty"]] = Field(default_factory=list)


class StoryResponse(StrictModel):
    story_id: str
    story_type: StoryType
    title: str
    eyebrow: str
    body: str
    author_name: str
    business_kind: str
    emoji: str
    palette: str
    cta_label: str | None = None
    cta_action: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)
    viewed: bool = False
    responded: bool = False
    is_own: bool = False
    created_at: datetime
    expires_at: datetime | None = None


class StoryListResponse(StrictModel):
    business_id: str
    items: list[StoryResponse]


class StoryViewResponse(StrictModel):
    story_id: str
    viewed: bool


class CollaborationResponseCreate(StrictModel):
    message: str = Field(min_length=3, max_length=1_000)


class CollaborationResponseResult(StrictModel):
    response_id: str
    story_id: str
    responder_business_id: str
    status: Literal["SENT", "ACCEPTED", "DECLINED"]
    message: str
    created_at: datetime


class BayesianPosteriorResponse(StrictModel):
    business_kind: str
    sprint_id: SprintId
    effects: list[BayesianEffect]


class ModelInfo(StrictModel):
    runtime_policy: str
    base_model: str
    lora_adapter: str
    production_baseline: str
    stage0: dict[str, Any]
    stage1: dict[str, Any]
    reft_decision: str
    stage2_model_version: str
    simulator_version: str
    honest_limitations: list[str]


class HealthResponse(StrictModel):
    status: Literal["ok"]
    app: str
    environment: str
    database: str
