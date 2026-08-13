from __future__ import annotations

import logging
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles

from app.agent.registry import get_action_registry
from app.agent.runtime import (
    DecisionAgentRuntime,
    DisabledAgentProvider,
    LlamaCppAgentProvider,
    LocalPeftAgentProvider,
)
from app.api import router
from app.config import Settings, get_settings
from app.db import Database
from app.fixtures import seed_demo_data
from app.logging import configure_logging
from app.services.bayesian import BayesianPriorService
from app.services.business_state import BusinessStateAdapter
from app.services.businesses import BusinessService
from app.services.decisions import DecisionService
from app.services.experiments import ExperimentService
from app.services.knowledge import KnowledgeService
from app.services.planning import DecisionPlanningService
from app.services.policy import (
    LocalQwenLoRAPolicy,
    RemoteLLMPolicy,
    ResilientPolicy,
    TemplatePolicy,
)
from app.services.precheck import HardPrecheck
from app.services.products import ProductGateway
from app.services.ranking import CandidateRanker
from app.services.simulator import MonteCarloSimulator
from app.services.stories import StoryService
from app.services.workspace import IndustryWorkspaceService
from app.services.world_model import (
    LLMWorldModel,
    ResilientWorldModel,
    TemplateWorldModel,
)

logger = logging.getLogger(__name__)
FRONTEND_DIR = Path(__file__).with_name("frontend")


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)
    db = Database(settings.database_url)

    template_policy = TemplatePolicy()
    if settings.policy_provider == "local_lora":
        primary_policy = LocalQwenLoRAPolicy(settings.base_model, settings.lora_adapter_path)
    elif settings.policy_provider == "remote":
        primary_policy = RemoteLLMPolicy()
    else:
        primary_policy = template_policy
    policy = ResilientPolicy(primary_policy, template_policy)

    action_registry = get_action_registry()
    if settings.agent_provider == "local_peft":
        agent_provider = LocalPeftAgentProvider(
            settings.base_model,
            settings.base_model_revision,
            settings.lora_adapter_path,
            settings.runtime_manifest_path,
        )
    elif settings.agent_provider == "llama_cpp":
        agent_provider = LlamaCppAgentProvider(
            settings.agent_llm_url,
            settings.agent_llm_model,
            settings.agent_timeout_seconds,
        )
    else:
        agent_provider = DisabledAgentProvider()
    agent_runtime = DecisionAgentRuntime(agent_provider, action_registry)

    template_world = TemplateWorldModel(settings)
    if settings.world_model_provider == "llm":
        primary_world = LLMWorldModel(None)
    else:
        primary_world = template_world
    world_model = ResilientWorldModel(primary_world, template_world)

    state_adapter = BusinessStateAdapter()
    knowledge_service = KnowledgeService(
        dimensions=settings.rag_embedding_dimensions,
        top_k=settings.rag_top_k,
    )
    bayesian_service = BayesianPriorService(settings.bayesian_prior_min_strength)
    product_gateway = ProductGateway(settings)
    planning_service = DecisionPlanningService()
    story_service = StoryService()
    workspace_service = IndustryWorkspaceService(state_adapter)
    decision_service = DecisionService(
        settings=settings,
        state_adapter=state_adapter,
        policy=policy,
        precheck=HardPrecheck(settings),
        world_model=world_model,
        simulator=MonteCarloSimulator(settings),
        product_gateway=product_gateway,
        ranker=CandidateRanker(settings),
        knowledge=knowledge_service,
        bayesian=bayesian_service,
        planning=planning_service,
        agent=agent_runtime,
    )
    experiment_service = ExperimentService(
        product_gateway,
        bayesian_service,
        planning_service,
        story_service,
    )
    business_service = BusinessService(state_adapter)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        db.create_schema()
        with db.session_factory() as session:
            seed_demo_data(session)
            knowledge_service.seed(session)
            bayesian_service.seed(session)
            bayesian_service.recompute(session)
            story_service.seed(session)
            session.commit()
        logger.info("application_started")
        yield
        db.dispose()
        logger.info("application_stopped")

    app = FastAPI(
        title="Альфа-Лига API",
        version="0.3.0",
        description=(
            "RAG-guided Bayesian business-decision simulation with Monte Carlo risk. "
            "All Alfa product connectors are explicitly marked MOCK in this demo."
        ),
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.state.settings = settings
    app.state.db = db
    app.state.state_adapter = state_adapter
    app.state.product_gateway = product_gateway
    app.state.decision_service = decision_service
    app.state.experiment_service = experiment_service
    app.state.business_service = business_service
    app.state.knowledge_service = knowledge_service
    app.state.bayesian_service = bayesian_service
    app.state.planning_service = planning_service
    app.state.workspace_service = workspace_service
    app.state.story_service = story_service
    app.state.agent_runtime = agent_runtime
    app.include_router(router)
    app.mount("/web", StaticFiles(directory=FRONTEND_DIR, html=True), name="web")

    @app.get("/", include_in_schema=False)
    def frontend_home() -> RedirectResponse:
        return RedirectResponse(url="/web/alfa-reg.html")

    @app.middleware("http")
    async def request_log(request: Request, call_next):  # type: ignore[no-untyped-def]
        started = time.perf_counter()
        response = await call_next(request)
        logger.info(
            "request_completed",
            extra={
                "method": request.method,
                "path": request.url.path,
                "status_code": response.status_code,
                "duration_ms": round((time.perf_counter() - started) * 1_000, 2),
            },
        )
        return response

    return app


app = create_app()
