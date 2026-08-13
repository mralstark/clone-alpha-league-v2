from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent.contract import CONTRACT_HASH, PROTOCOL_VERSION
from app.agent.runtime import DecisionAgentRuntime
from app.agent.schemas import AgentStepTrace, CritiqueOutput, PlanOutput
from app.config import Settings
from app.industry import METRIC_LABELS, normalize_business_kind
from app.models import DecisionRequest, SimulationRun, SprintCandidate
from app.schemas import (
    BankEffect,
    BlockedCandidate,
    BusinessState,
    CandidateSpec,
    DecisionCard,
    DecisionCreate,
    DecisionOverrides,
    DecisionResponse,
    DecisionTrace,
    FinalDecision,
    KnowledgeEvidence,
    ModelingAssumptions,
    ResimulateRequest,
    ResimulateResponse,
)
from app.services.bayesian import BayesianPriorService
from app.services.business_state import BusinessStateAdapter
from app.services.knowledge import KnowledgeService
from app.services.planning import DecisionPlanningService
from app.services.policy import ResilientPolicy
from app.services.precheck import HardPrecheck, PrecheckOutcome
from app.services.products import ProductGateway
from app.services.ranking import CandidateRanker
from app.services.simulator import MonteCarloSimulator
from app.services.world_model import ResilientWorldModel


class DecisionNotFoundError(LookupError):
    pass


class CandidateNotFoundError(LookupError):
    pass


@dataclass
class EvaluatedCandidate:
    row: SprintCandidate
    simulation_row: SimulationRun | None
    card: DecisionCard | None
    blocked: BlockedCandidate | None
    rules: list[str]
    assumptions: list[str]
    risk_flags: list[str]
    reasons: list[str]


class DecisionService:
    def __init__(
        self,
        settings: Settings,
        state_adapter: BusinessStateAdapter,
        policy: ResilientPolicy,
        precheck: HardPrecheck,
        world_model: ResilientWorldModel,
        simulator: MonteCarloSimulator,
        product_gateway: ProductGateway,
        ranker: CandidateRanker,
        knowledge: KnowledgeService,
        bayesian: BayesianPriorService,
        planning: DecisionPlanningService,
        agent: DecisionAgentRuntime,
    ):
        self.settings = settings
        self.state_adapter = state_adapter
        self.policy = policy
        self.precheck = precheck
        self.world_model = world_model
        self.simulator = simulator
        self.product_gateway = product_gateway
        self.ranker = ranker
        self.knowledge = knowledge
        self.bayesian = bayesian
        self.planning = planning
        self.agent = agent

    def create(self, session: Session, request: DecisionCreate) -> DecisionResponse:
        state = self.state_adapter.build(session, request.business_id)
        limits = self.precheck.resolve_limits(state, request.overrides)
        evidence = self.knowledge.search(
            session,
            request.request,
            business_kind=state.business_kind,
            state=state,
        )
        plan, plan_step = self.agent.plan(
            state,
            request.request,
            limits,
            request.conversation_context,
        )
        fallback_specs = self.policy.propose(state, request.request, request.mode)
        specs, clarifying_question, propose_step = self.agent.propose(
            state,
            request.request,
            request.mode,
            plan,
            evidence,
            fallback_specs,
            request.conversation_context,
        )
        decision_id = f"dec_{uuid4().hex}"
        model_versions = self._model_versions()

        evaluated = [
            self._evaluate_candidate(
                session=session,
                decision_id=decision_id,
                state=state,
                spec=spec,
                limits=limits,
                seed=request.seed,
                ordinal=index,
                model_versions=model_versions,
                evidence=self._evidence_for_sprint(evidence, spec.sprint_id),
                modeling_assumptions=request.modeling_assumptions,
            )
            for index, spec in enumerate(specs)
        ]
        cards = sorted(
            [item.card for item in evaluated if item.card is not None],
            key=lambda item: item.rank_score,
            reverse=True,
        )[:3]
        blocked = [item.blocked for item in evaluated if item.blocked is not None]
        explanation, explain_step = self.agent.explain(cards, blocked)
        problem_summary = plan.problem_summary or self._problem_summary(state, request.request)
        top_bank_effect = cards[0].bank_effect if cards else None
        specs_by_candidate = {
            item.row.id: CandidateSpec.model_validate(item.row.spec) for item in evaluated
        }
        readiness = self.planning.readiness(state)
        recommendation = self.planning.recommendation(
            state,
            cards,
            specs_by_candidate,
            request.modeling_assumptions,
        )
        recommendation = self._apply_agent_explanation(recommendation, cards, explanation)
        trace = self._build_trace(
            state,
            evaluated,
            cards,
            model_versions,
            evidence,
            plan,
            [plan_step, propose_step, explain_step],
            explanation,
            clarifying_question,
            request.modeling_assumptions,
        )

        stored_overrides = request.overrides.model_dump(mode="json", exclude_none=True)
        stored_overrides["modeling_assumptions"] = request.modeling_assumptions.model_dump(
            mode="json"
        )

        session.add(
            DecisionRequest(
                id=decision_id,
                business_id=request.business_id,
                mode=request.mode.value,
                request_text=request.request,
                overrides=stored_overrides,
                seed=request.seed,
                business_state=state.model_dump(mode="json"),
                problem_summary=problem_summary,
                decision_trace=trace.model_dump(mode="json"),
                bank_effect=(top_bank_effect.model_dump(mode="json") if top_bank_effect else {}),
                model_versions=model_versions,
            )
        )
        for item in evaluated:
            session.add(item.row)
            if item.simulation_row is not None:
                session.add(item.simulation_row)
        session.commit()

        return DecisionResponse(
            decision_id=decision_id,
            business_state=state,
            problem_summary=problem_summary,
            best_candidates=cards,
            blocked_candidates=blocked,
            decision_trace=trace,
            bank_effect=top_bank_effect,
            model_versions=model_versions,
            readiness=readiness,
            recommendation=recommendation,
            clarifying_question=clarifying_question,
        )

    def get(self, session: Session, decision_id: str) -> DecisionResponse:
        row = session.get(DecisionRequest, decision_id)
        if row is None:
            raise DecisionNotFoundError(decision_id)
        candidates = list(
            session.scalars(
                select(SprintCandidate)
                .where(SprintCandidate.decision_id == decision_id)
                .order_by(SprintCandidate.rank_score.desc().nullslast(), SprintCandidate.created_at)
            )
        )
        cards = [DecisionCard.model_validate(item.card) for item in candidates if item.card]
        cards = sorted(cards, key=lambda item: item.rank_score, reverse=True)[:3]
        blocked = [
            BlockedCandidate(
                candidate_id=item.id,
                sprint_id=item.sprint_id,
                name=item.title,
                decision=item.decision,
                reasons=list(item.reasons),
            )
            for item in candidates
            if not item.card
        ]
        bank_effect = BankEffect.model_validate(row.bank_effect) if row.bank_effect else None
        state = BusinessState.model_validate(row.business_state)
        specs_by_candidate = {
            item.id: CandidateSpec.model_validate(item.spec) for item in candidates
        }
        _, modeling_assumptions = self._stored_controls(row.overrides)
        trace = DecisionTrace.model_validate(row.decision_trace)
        recommendation = self.planning.recommendation(
            state,
            cards,
            specs_by_candidate,
            modeling_assumptions,
        )
        explanation = (
            CritiqueOutput.model_validate(trace.agent_explanation)
            if trace.agent_explanation
            else None
        )
        recommendation = self._apply_agent_explanation(recommendation, cards, explanation)
        return DecisionResponse(
            decision_id=row.id,
            business_state=state,
            problem_summary=row.problem_summary,
            best_candidates=cards,
            blocked_candidates=blocked,
            decision_trace=trace,
            bank_effect=bank_effect,
            model_versions=dict(row.model_versions),
            readiness=self.planning.readiness(state),
            recommendation=recommendation,
            clarifying_question=trace.clarifying_question,
        )

    def get_trace(self, session: Session, decision_id: str) -> DecisionTrace:
        row = session.get(DecisionRequest, decision_id)
        if row is None:
            raise DecisionNotFoundError(decision_id)
        return DecisionTrace.model_validate(row.decision_trace)

    def resimulate(
        self,
        session: Session,
        candidate_id: str,
        request: ResimulateRequest,
    ) -> ResimulateResponse:
        candidate_row = session.get(SprintCandidate, candidate_id)
        if candidate_row is None:
            raise CandidateNotFoundError(candidate_id)
        decision_row = session.get(DecisionRequest, candidate_row.decision_id)
        if decision_row is None:
            raise DecisionNotFoundError(candidate_row.decision_id)

        state = BusinessState.model_validate(decision_row.business_state)
        spec = CandidateSpec.model_validate(candidate_row.spec)
        updates: dict[str, Any] = {}
        if request.parameters is not None:
            parameter_updates = request.parameters.model_dump(exclude_unset=True)
            updates["parameters"] = spec.parameters.model_copy(update=parameter_updates)
        if request.budget is not None:
            updates["budget"] = request.budget
        if request.duration_days is not None:
            updates["duration_days"] = request.duration_days
        spec = spec.model_copy(update=updates)
        overrides, modeling_assumptions = self._stored_controls(decision_row.overrides)
        limits = self.precheck.resolve_limits(state, overrides)
        pre = self.precheck.check_before_simulation(state, spec, limits)
        candidate_row.spec = spec.model_dump(mode="json")

        if pre.decision != FinalDecision.APPROVE:
            candidate_row.decision = pre.decision.value
            candidate_row.reasons = pre.reasons
            candidate_row.rank_score = None
            candidate_row.card = None
            session.commit()
            return ResimulateResponse(
                candidate_id=candidate_id,
                decision=pre.decision,
                reasons=pre.reasons,
                card=None,
                simulation=None,
            )

        world = self.bayesian.apply(
            session,
            state.business_kind,
            spec.sprint_id,
            self.world_model.infer(state, spec),
        )
        seed = request.seed
        if seed is None:
            seed = self.simulator.candidate_seed(decision_row.seed, spec.sprint_id)
        simulation = self.simulator.simulate(
            state,
            spec,
            world,
            seed,
            min_cash_reserve=limits.min_cash_reserve,
            modeling_assumptions=modeling_assumptions,
        )
        post = self.precheck.check_after_simulation(simulation, limits)
        simulation_row = SimulationRun(
            id=f"sim_{uuid4().hex}",
            candidate_id=candidate_id,
            seed=seed,
            simulator_version=simulation.simulator_version,
            input_data={
                "business_state": state.model_dump(mode="json"),
                "candidate": spec.model_dump(mode="json"),
                "world_model": world.model_dump(mode="json"),
                "modeling_assumptions": modeling_assumptions.model_dump(mode="json"),
                "resimulation": True,
            },
            output_data=simulation.model_dump(mode="json"),
        )
        session.add(simulation_row)

        if post.decision == FinalDecision.BLOCK:
            candidate_row.decision = FinalDecision.BLOCK.value
            candidate_row.reasons = post.reasons
            candidate_row.rank_score = None
            candidate_row.card = None
            session.commit()
            return ResimulateResponse(
                candidate_id=candidate_id,
                decision=FinalDecision.BLOCK,
                reasons=post.reasons,
                card=None,
                simulation=simulation,
            )

        products = self.product_gateway.execution_plan(session, spec)
        bank_effect = self.product_gateway.bank_effect(state, spec, simulation, products)
        evidence = [
            KnowledgeEvidence.model_validate(item)
            for item in (candidate_row.card or {}).get("evidence", [])
        ]
        evidence_score = max((item.relevance_score for item in evidence), default=0.0)
        score = self.ranker.score(spec, simulation, bank_effect, evidence_score=evidence_score)
        card = self._card(
            candidate_id,
            state,
            spec,
            simulation,
            bank_effect,
            products,
            world.assumptions,
            post.risk_flags,
            score,
            evidence,
            world.bayesian_updates,
        )
        candidate_row.decision = FinalDecision.APPROVE.value
        candidate_row.reasons = post.reasons
        candidate_row.rank_score = score
        candidate_row.card = card.model_dump(mode="json")
        session.commit()
        return ResimulateResponse(
            candidate_id=candidate_id,
            decision=FinalDecision.APPROVE,
            reasons=post.reasons,
            card=card,
            simulation=simulation,
        )

    def _evaluate_candidate(
        self,
        *,
        session: Session,
        decision_id: str,
        state: BusinessState,
        spec: CandidateSpec,
        limits: Any,
        seed: int,
        ordinal: int,
        model_versions: dict[str, str],
        evidence: list[KnowledgeEvidence],
        modeling_assumptions: ModelingAssumptions,
    ) -> EvaluatedCandidate:
        del model_versions
        candidate_id = f"cand_{uuid4().hex}"
        pre = self.precheck.check_before_simulation(state, spec, limits)
        if pre.decision != FinalDecision.APPROVE:
            row = self._candidate_row(candidate_id, decision_id, spec, pre)
            return EvaluatedCandidate(
                row=row,
                simulation_row=None,
                card=None,
                blocked=BlockedCandidate(
                    candidate_id=candidate_id,
                    sprint_id=spec.sprint_id,
                    name=spec.title,
                    decision=pre.decision,
                    reasons=pre.reasons,
                ),
                rules=pre.rules_fired,
                assumptions=[],
                risk_flags=pre.risk_flags,
                reasons=pre.reasons,
            )

        world = self.bayesian.apply(
            session,
            state.business_kind,
            spec.sprint_id,
            self.world_model.infer(state, spec),
        )
        simulation_seed = self.simulator.candidate_seed(seed, spec.sprint_id, ordinal)
        simulation = self.simulator.simulate(
            state,
            spec,
            world,
            simulation_seed,
            min_cash_reserve=limits.min_cash_reserve,
            modeling_assumptions=modeling_assumptions,
        )
        post = self.precheck.check_after_simulation(simulation, limits)
        simulation_row = SimulationRun(
            id=f"sim_{uuid4().hex}",
            candidate_id=candidate_id,
            seed=simulation_seed,
            simulator_version=simulation.simulator_version,
            input_data={
                "business_state": state.model_dump(mode="json"),
                "candidate": spec.model_dump(mode="json"),
                "world_model": world.model_dump(mode="json"),
                "modeling_assumptions": modeling_assumptions.model_dump(mode="json"),
                "resimulation": False,
            },
            output_data=simulation.model_dump(mode="json"),
        )

        combined_rules = [*pre.rules_fired, *post.rules_fired]
        combined_reasons = [*pre.reasons, *post.reasons]
        combined_risks = [*pre.risk_flags, *post.risk_flags]
        if world.fallback_used:
            combined_rules.append("WORLD_MODEL_FALLBACK")
        if post.decision == FinalDecision.BLOCK:
            outcome = PrecheckOutcome(
                FinalDecision.BLOCK,
                post.reasons,
                combined_rules,
                combined_risks,
            )
            row = self._candidate_row(candidate_id, decision_id, spec, outcome)
            return EvaluatedCandidate(
                row=row,
                simulation_row=simulation_row,
                card=None,
                blocked=BlockedCandidate(
                    candidate_id=candidate_id,
                    sprint_id=spec.sprint_id,
                    name=spec.title,
                    decision=FinalDecision.BLOCK,
                    reasons=post.reasons,
                ),
                rules=combined_rules,
                assumptions=world.assumptions,
                risk_flags=combined_risks,
                reasons=combined_reasons,
            )

        products = self.product_gateway.execution_plan(session, spec)
        bank_effect = self.product_gateway.bank_effect(state, spec, simulation, products)
        evidence_score = max((item.relevance_score for item in evidence), default=0.0)
        score = self.ranker.score(spec, simulation, bank_effect, evidence_score=evidence_score)
        risks = list(combined_risks)
        if simulation.expected_profit_delta < 0:
            risks.append("EXPECTED_PROFIT_NEGATIVE")
        risks.extend(world.low_confidence_reasons)
        risks = self._unique(risks)
        card = self._card(
            candidate_id,
            state,
            spec,
            simulation,
            bank_effect,
            products,
            world.assumptions,
            risks,
            score,
            evidence,
            world.bayesian_updates,
        )
        row = SprintCandidate(
            id=candidate_id,
            decision_id=decision_id,
            sprint_id=spec.sprint_id.value,
            title=spec.title,
            spec=spec.model_dump(mode="json"),
            decision=FinalDecision.APPROVE.value,
            reasons=combined_reasons,
            rank_score=score,
            card=card.model_dump(mode="json"),
        )
        return EvaluatedCandidate(
            row=row,
            simulation_row=simulation_row,
            card=card,
            blocked=None,
            rules=combined_rules,
            assumptions=world.assumptions,
            risk_flags=risks,
            reasons=combined_reasons,
        )

    @staticmethod
    def _candidate_row(
        candidate_id: str,
        decision_id: str,
        spec: CandidateSpec,
        outcome: PrecheckOutcome,
    ) -> SprintCandidate:
        return SprintCandidate(
            id=candidate_id,
            decision_id=decision_id,
            sprint_id=spec.sprint_id.value,
            title=spec.title,
            spec=spec.model_dump(mode="json"),
            decision=outcome.decision.value,
            reasons=outcome.reasons,
            rank_score=None,
            card=None,
        )

    def _card(
        self,
        candidate_id: str,
        state: BusinessState,
        spec: CandidateSpec,
        simulation: Any,
        bank_effect: BankEffect,
        products: list[Any],
        assumptions: list[str],
        risks: list[str],
        rank_score: float,
        evidence: list[KnowledgeEvidence],
        bayesian_updates: list[Any],
    ) -> DecisionCard:
        kind = normalize_business_kind(state.business_kind)
        facts = [
            f"industry={kind}",
            f"repeat_rate={float(state.repeat_rate.value or 0):.1%}",
            f"contribution_margin={float(state.contribution_margin.value or 0):.1%}",
            f"cash_balance={float(state.cash_balance.value or 0):.0f} ₽",
        ]
        if kind == "horeca":
            facts.append(f"morning_utilization={float(state.morning_utilization.value or 0):.1%}")
        elif kind == "ecommerce":
            facts.extend(
                [
                    f"conversion_rate={self._industry_value(state, 'conversion_rate'):.1%}",
                    f"return_rate={self._industry_value(state, 'return_rate'):.1%}",
                ]
            )
        elif kind == "beauty":
            facts.extend(
                [
                    f"master_utilization={self._industry_value(state, 'master_utilization'):.1%}",
                    f"no_show_rate={self._industry_value(state, 'no_show_rate'):.1%}",
                ]
            )
        return DecisionCard(
            candidate_id=candidate_id,
            sprint_id=spec.sprint_id,
            name=spec.title,
            decision=FinalDecision.APPROVE,
            budget=spec.budget,
            duration_days=spec.duration_days,
            kpi_success_probability=simulation.success_probability,
            p10=simulation.p10,
            p50=simulation.p50,
            p90=simulation.p90,
            expected_financial_effect=simulation.expected_profit_delta,
            cvar10_loss=simulation.cvar10_loss,
            worst_case_loss=simulation.worst_case_loss,
            risks=self._unique(risks),
            facts=facts,
            assumptions=self._unique(assumptions),
            stop_conditions=spec.stop_conditions,
            recommended_products=products,
            requires_confirmation=any(item.requires_confirmation for item in products),
            bank_effect=bank_effect,
            rank_score=rank_score,
            simulation=simulation,
            evidence=evidence,
            bayesian_updates=bayesian_updates,
        )

    def _build_trace(
        self,
        state: BusinessState,
        evaluated: list[EvaluatedCandidate],
        cards: list[DecisionCard],
        model_versions: dict[str, str],
        evidence: list[KnowledgeEvidence],
        plan: PlanOutput,
        agent_steps: list[AgentStepTrace],
        explanation: CritiqueOutput | None,
        clarifying_question: str | None,
        modeling_assumptions: ModelingAssumptions,
    ) -> DecisionTrace:
        facts = [
            (
                "Агрегаты рассчитаны из 60-дневного synthetic fixture; "
                "raw transactions не передавались policy."
            ),
            f"repeat_rate={float(state.repeat_rate.value or 0):.1%}",
            f"peer_gap={float(state.peer_gap.value or 0):.1%}",
            f"contribution_margin={float(state.contribution_margin.value or 0):.1%}",
            f"cash_balance={float(state.cash_balance.value or 0):.0f} ₽",
            f"data_coverage={float(state.data_coverage.value or 0):.1%}",
            f"business_kind={normalize_business_kind(state.business_kind)}",
        ]
        rules = self._unique(item for result in evaluated for item in result.rules)
        if self.policy.last_fallback_used:
            rules.append("POLICY_FALLBACK_TO_TEMPLATE")
        assumptions = self._unique(item for result in evaluated for item in result.assumptions)
        assumptions.extend(
            [
                (
                    "Дизайн пилота: "
                    f"тест {modeling_assumptions.test_group_pct:.0f}%, "
                    f"контроль {modeling_assumptions.control_group_pct:.0f}%, "
                    f"минимальный эффект {modeling_assumptions.minimum_effect_pct:.0f}%."
                ),
                (
                    "Стресс-сценарий: "
                    f"спрос {modeling_assumptions.demand_shift_pct:+.0f}%, "
                    f"себестоимость {modeling_assumptions.cost_shift_pct:+.0f}%, "
                    f"резерв мощности {modeling_assumptions.capacity_buffer_pct:.0f}%."
                ),
            ]
        )
        if self.policy.last_fallback_used and self.policy.last_error:
            assumptions.append(f"Primary policy unavailable: {self.policy.last_error}")
        forecasts = [
            (
                f"{card.sprint_id.value}: success={card.kpi_success_probability:.1%}, "
                f"profit p10/p50/p90={card.p10:.0f}/{card.p50:.0f}/{card.p90:.0f} ₽"
            )
            for card in cards
        ]
        risk_flags = self._unique(item for result in evaluated for item in result.risk_flags)
        reasons = self._unique(item for result in evaluated for item in result.reasons)
        return DecisionTrace(
            facts_used=facts,
            missing_data=list(state.missing_fields),
            rules_fired=rules,
            assumptions=assumptions,
            numeric_forecasts=forecasts,
            risk_flags=risk_flags,
            decision_reasons=reasons,
            model_versions=model_versions,
            retrieved_evidence=evidence,
            agent_steps=[item.model_dump(mode="json") for item in agent_steps],
            agent_plan=plan.model_dump(mode="json"),
            agent_explanation=(explanation.model_dump(mode="json") if explanation else {}),
            clarifying_question=clarifying_question,
            contract_hash=CONTRACT_HASH,
        )

    @staticmethod
    def _problem_summary(state: BusinessState, user_request: str) -> str:
        kind = normalize_business_kind(state.business_kind)
        repeat = float(state.repeat_rate.value or 0.0)
        peer_gap = float(state.peer_gap.value or 0.0)
        repeat_label = METRIC_LABELS[kind]["repeat_rate"]
        return (
            f"{state.business_name} ({kind}). Запрос: {user_request} "
            f"Текущий показатель «{repeat_label}» — {repeat:.1%}, разрыв с peer — "
            f"{peer_gap:.1%}. Нужен ограниченный обратимый тест с положительной "
            "маржинальной прибылью и сохранением денежного резерва."
        )

    @staticmethod
    def _industry_value(state: BusinessState, metric_id: str) -> float:
        metric = state.industry_metrics.get(metric_id)
        return float(metric.value or 0) if metric else 0.0

    def _model_versions(self) -> dict[str, str]:
        policy = self.policy.version
        if self.policy.last_fallback_used:
            policy = f"{policy} -> template-policy-v1 fallback"
        return {
            "policy": policy,
            "agent_protocol": PROTOCOL_VERSION,
            "agent_contract": CONTRACT_HASH,
            "agent_provider": self.agent.provider.name,
            "world_model": self.settings.world_model_version,
            "simulator": self.settings.simulator_version,
            "retrieval": self.knowledge.embedder.version,
            "bayesian": self.bayesian.version,
            "production_baseline": "DB RAG + Bayesian Monte Carlo",
        }

    @staticmethod
    def _stored_controls(
        raw: dict[str, Any] | None,
    ) -> tuple[DecisionOverrides, ModelingAssumptions]:
        payload = dict(raw or {})
        assumptions = ModelingAssumptions.model_validate(
            payload.pop("modeling_assumptions", {})
        )
        overrides = DecisionOverrides.model_validate(
            {key: value for key, value in payload.items() if key in DecisionOverrides.model_fields}
        )
        return overrides, assumptions

    def _apply_agent_explanation(
        self,
        recommendation: Any,
        cards: list[DecisionCard],
        explanation: CritiqueOutput | None,
    ) -> Any:
        if recommendation is None or not cards:
            return recommendation
        definition = self.agent.registry.get(cards[0].sprint_id.value)
        updates: dict[str, Any] = {
            "recommendation_type": definition.recommendation_type.value,
        }
        if explanation is not None:
            updates.update(
                {
                    "headline": explanation.headline,
                    "executive_summary": explanation.executive_summary,
                    "why_this_option": explanation.why_this_option,
                    "caveats": explanation.caveats,
                    "next_step": explanation.next_step,
                }
            )
        return recommendation.model_copy(update=updates)

    @staticmethod
    def _evidence_for_sprint(
        evidence: list[KnowledgeEvidence], sprint_id: Any
    ) -> list[KnowledgeEvidence]:
        matching = [item for item in evidence if item.sprint_id in {None, sprint_id}]
        return matching[:3]

    @staticmethod
    def _unique(values: Iterable[str]) -> list[str]:
        return list(dict.fromkeys(value for value in values if value))
