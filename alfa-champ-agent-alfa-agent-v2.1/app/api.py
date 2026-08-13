from __future__ import annotations

from collections.abc import Iterator

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.agent.contract import CONTRACT_HASH, PROTOCOL_VERSION
from app.agent.registry import get_action_registry
from app.schemas import (
    AgentStatus,
    BayesianPosteriorResponse,
    BusinessRegistration,
    BusinessRegistrationResponse,
    BusinessState,
    CollaborationResponseCreate,
    CollaborationResponseResult,
    DataReadiness,
    DecisionCreate,
    DecisionResponse,
    DecisionTrace,
    ExperimentCreate,
    ExperimentOutcomeCreate,
    ExperimentResponse,
    ExperimentTaskUpdate,
    HealthResponse,
    IndustryWorkspaceResponse,
    KnowledgeSearchResponse,
    ModelInfo,
    ProductInfo,
    ResimulateRequest,
    ResimulateResponse,
    SprintId,
    StoryCreate,
    StoryListResponse,
    StoryResponse,
    StoryType,
    StoryViewResponse,
)
from app.services.business_state import BusinessNotFoundError
from app.services.decisions import (
    CandidateNotFoundError,
    DecisionNotFoundError,
)
from app.services.experiments import (
    ExperimentNotFoundError,
    ExperimentValidationError,
)
from app.services.stories import StoryNotFoundError, StoryValidationError

router = APIRouter(prefix="/api")


def get_session(request: Request) -> Iterator[Session]:
    with request.app.state.db.session_factory() as session:
        yield session


@router.get("/health", response_model=HealthResponse)
def health(request: Request, session: Session = Depends(get_session)) -> HealthResponse:
    session.execute(text("SELECT 1"))
    settings = request.app.state.settings
    return HealthResponse(
        status="ok",
        app=settings.app_name,
        environment=settings.app_env,
        database="ok",
    )


@router.get("/model/info", response_model=ModelInfo)
def model_info(request: Request) -> ModelInfo:
    settings = request.app.state.settings
    return ModelInfo(
        runtime_policy=(
            f"agent={settings.agent_provider}; policy={settings.policy_provider}; "
            "deterministic fallback"
        ),
        base_model=settings.base_model,
        lora_adapter=settings.lora_adapter_path,
        production_baseline="DB RAG + Bayesian Monte Carlo; deterministic policy by default",
        stage0={
            "status": "PASS_TECHNICAL_FEASIBILITY",
            "model": "Qwen/Qwen1.5-0.5B",
            "reft_trainable_parameters": 8_196,
            "peak_vram_mib": 1_522,
            "validation_loss_initial": 2.3876,
            "validation_loss_final": 2.3552,
        },
        stage1={
            "status": "MIXED_ON_PRIMARY_METRIC",
            "seeds": 5,
            "lora_only_standard_loss": 0.05705,
            "lora_only_standard_em": 0.695,
            "joint_from_start_standard_loss": 0.05601,
            "staged_standard_loss": 0.05649,
            "conclusion": (
                "Staged benefit was not statistically stable and did not improve "
                "structured generation."
            ),
        },
        reft_decision=(
            "ReFT remains a research branch; staged LoRA→ReFT is excluded from the MVP baseline."
        ),
        stage2_model_version=settings.stage2_model_version,
        simulator_version=settings.simulator_version,
        honest_limitations=[
            (
                "LoRA is an optional policy provider; deterministic contracts keep "
                "the demo available."
            ),
            "Alfa product integrations are MOCK plans and do not claim undocumented public APIs.",
            "The initial priors and synthetic business baseline are demonstration assumptions.",
            "RAG uses reproducible lexical vectors for the small MVP corpus, not a transformer.",
            "The replay loop is RL-ready; no online RL or production RL policy is claimed.",
        ],
    )


@router.get("/agent/status", response_model=AgentStatus)
def agent_status(request: Request) -> AgentStatus:
    settings = request.app.state.settings
    provider = request.app.state.agent_runtime.provider
    ready, release_status, detail = provider.readiness()
    return AgentStatus(
        protocol_version=PROTOCOL_VERSION,
        action_schema_version=get_action_registry().schema_version,
        contract_hash=CONTRACT_HASH,
        provider=provider.name,
        ready=ready,
        release_status=release_status,
        base_model=settings.base_model,
        base_model_revision=settings.base_model_revision,
        adapter_path=settings.lora_adapter_path,
        detail=detail,
    )


@router.get("/products", response_model=list[ProductInfo])
def products(request: Request, session: Session = Depends(get_session)) -> list[ProductInfo]:
    return request.app.state.product_gateway.list_products(session)


@router.post(
    "/businesses",
    response_model=BusinessRegistrationResponse,
    status_code=status.HTTP_201_CREATED,
)
def register_business(
    payload: BusinessRegistration,
    request: Request,
    session: Session = Depends(get_session),
) -> BusinessRegistrationResponse:
    return request.app.state.business_service.register(session, payload)


@router.get("/businesses/{business_id}/state", response_model=BusinessState)
def business_state(
    business_id: str,
    request: Request,
    session: Session = Depends(get_session),
) -> BusinessState:
    try:
        return request.app.state.state_adapter.build(session, business_id)
    except BusinessNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Business not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get(
    "/businesses/{business_id}/workspace",
    response_model=IndustryWorkspaceResponse,
)
def business_workspace(
    business_id: str,
    request: Request,
    session: Session = Depends(get_session),
) -> IndustryWorkspaceResponse:
    try:
        return request.app.state.workspace_service.build(session, business_id)
    except BusinessNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Business not found") from exc


@router.get(
    "/businesses/{business_id}/readiness",
    response_model=DataReadiness,
)
def business_readiness(
    business_id: str,
    request: Request,
    session: Session = Depends(get_session),
) -> DataReadiness:
    try:
        state = request.app.state.state_adapter.build(session, business_id)
    except BusinessNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Business not found") from exc
    return request.app.state.planning_service.readiness(state)


@router.get("/knowledge/search", response_model=KnowledgeSearchResponse)
def search_knowledge(
    query: str,
    request: Request,
    business_id: str = "coffee_demo",
    session: Session = Depends(get_session),
) -> KnowledgeSearchResponse:
    try:
        state = request.app.state.state_adapter.build(session, business_id)
    except BusinessNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Business not found") from exc
    items = request.app.state.knowledge_service.search(
        session,
        query,
        business_kind=state.business_kind,
        state=state,
    )
    return KnowledgeSearchResponse(
        query=query,
        business_kind=state.business_kind,
        items=items,
    )


@router.get("/model/priors/{sprint_id}", response_model=BayesianPosteriorResponse)
def bayesian_priors(
    sprint_id: SprintId,
    request: Request,
    business_id: str = "coffee_demo",
    session: Session = Depends(get_session),
) -> BayesianPosteriorResponse:
    try:
        state = request.app.state.state_adapter.build(session, business_id)
    except BusinessNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Business not found") from exc
    return BayesianPosteriorResponse(
        business_kind=state.business_kind,
        sprint_id=sprint_id,
        effects=request.app.state.bayesian_service.summaries(
            session,
            state.business_kind,
            sprint_id,
        ),
    )


@router.post(
    "/decisions",
    response_model=DecisionResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_decision(
    payload: DecisionCreate,
    request: Request,
    session: Session = Depends(get_session),
) -> DecisionResponse:
    try:
        return request.app.state.decision_service.create(session, payload)
    except BusinessNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Business not found") from exc


@router.get("/decisions/{decision_id}", response_model=DecisionResponse)
def get_decision(
    decision_id: str,
    request: Request,
    session: Session = Depends(get_session),
) -> DecisionResponse:
    try:
        return request.app.state.decision_service.get(session, decision_id)
    except DecisionNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Decision not found") from exc


@router.get("/decisions/{decision_id}/trace", response_model=DecisionTrace)
def get_decision_trace(
    decision_id: str,
    request: Request,
    session: Session = Depends(get_session),
) -> DecisionTrace:
    try:
        return request.app.state.decision_service.get_trace(session, decision_id)
    except DecisionNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Decision not found") from exc


@router.post(
    "/candidates/{candidate_id}/resimulate",
    response_model=ResimulateResponse,
)
def resimulate_candidate(
    candidate_id: str,
    payload: ResimulateRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> ResimulateResponse:
    try:
        return request.app.state.decision_service.resimulate(session, candidate_id, payload)
    except CandidateNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Candidate not found") from exc
    except DecisionNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Decision not found") from exc


@router.post(
    "/experiments",
    response_model=ExperimentResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_experiment(
    payload: ExperimentCreate,
    request: Request,
    session: Session = Depends(get_session),
) -> ExperimentResponse:
    try:
        return request.app.state.experiment_service.create(session, payload)
    except ExperimentValidationError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.patch(
    "/experiments/{experiment_id}/outcome",
    response_model=ExperimentResponse,
)
def record_experiment_outcome(
    experiment_id: str,
    payload: ExperimentOutcomeCreate,
    request: Request,
    session: Session = Depends(get_session),
) -> ExperimentResponse:
    try:
        return request.app.state.experiment_service.record_outcome(session, experiment_id, payload)
    except ExperimentNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Experiment not found") from exc
    except ExperimentValidationError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/experiments/{experiment_id}", response_model=ExperimentResponse)
def get_experiment(
    experiment_id: str,
    request: Request,
    session: Session = Depends(get_session),
) -> ExperimentResponse:
    try:
        return request.app.state.experiment_service.get(session, experiment_id)
    except ExperimentNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Experiment not found") from exc


@router.get(
    "/businesses/{business_id}/experiments",
    response_model=list[ExperimentResponse],
)
def list_business_experiments(
    business_id: str,
    request: Request,
    session: Session = Depends(get_session),
) -> list[ExperimentResponse]:
    return request.app.state.experiment_service.list_for_business(session, business_id)


@router.patch(
    "/experiments/{experiment_id}/tasks/{task_id}",
    response_model=ExperimentResponse,
)
def update_experiment_task(
    experiment_id: str,
    task_id: str,
    payload: ExperimentTaskUpdate,
    request: Request,
    session: Session = Depends(get_session),
) -> ExperimentResponse:
    try:
        return request.app.state.experiment_service.update_task(
            session, experiment_id, task_id, payload
        )
    except ExperimentNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Experiment not found") from exc
    except ExperimentValidationError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post(
    "/experiments/{experiment_id}/launch",
    response_model=ExperimentResponse,
)
def launch_experiment(
    experiment_id: str,
    request: Request,
    session: Session = Depends(get_session),
) -> ExperimentResponse:
    try:
        return request.app.state.experiment_service.launch(session, experiment_id)
    except ExperimentNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Experiment not found") from exc
    except ExperimentValidationError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get(
    "/businesses/{business_id}/stories",
    response_model=StoryListResponse,
)
def list_stories(
    business_id: str,
    request: Request,
    q: str | None = None,
    story_type: StoryType | None = None,
    session: Session = Depends(get_session),
) -> StoryListResponse:
    try:
        return request.app.state.story_service.list(
            session,
            business_id,
            query=q,
            story_type=story_type,
        )
    except StoryValidationError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post(
    "/businesses/{business_id}/stories",
    response_model=StoryResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_collaboration_story(
    business_id: str,
    payload: StoryCreate,
    request: Request,
    session: Session = Depends(get_session),
) -> StoryResponse:
    try:
        return request.app.state.story_service.create_collaboration(session, business_id, payload)
    except StoryValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/stories/{story_id}/views", response_model=StoryViewResponse)
def mark_story_viewed(
    story_id: str,
    business_id: str,
    request: Request,
    session: Session = Depends(get_session),
) -> StoryViewResponse:
    try:
        return request.app.state.story_service.mark_viewed(session, story_id, business_id)
    except StoryNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Story not found") from exc
    except StoryValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post(
    "/stories/{story_id}/responses",
    response_model=CollaborationResponseResult,
    status_code=status.HTTP_201_CREATED,
)
def respond_to_collaboration(
    story_id: str,
    business_id: str,
    payload: CollaborationResponseCreate,
    request: Request,
    session: Session = Depends(get_session),
) -> CollaborationResponseResult:
    try:
        return request.app.state.story_service.respond(session, story_id, business_id, payload)
    except StoryNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Story not found") from exc
    except StoryValidationError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/training/export-replay", response_class=Response)
def export_replay(
    request: Request,
    session: Session = Depends(get_session),
) -> Response:
    content = request.app.state.experiment_service.export_replay_jsonl(session)
    return Response(
        content=content,
        media_type="application/x-ndjson",
        headers={"Content-Disposition": "attachment; filename=alfa_liga_replay.jsonl"},
    )
