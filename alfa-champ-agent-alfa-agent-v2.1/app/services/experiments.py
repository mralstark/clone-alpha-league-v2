from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.industry import normalize_business_kind
from app.models import DecisionRequest, Experiment, ExperimentOutcome, SprintCandidate
from app.schemas import (
    BayesianEffect,
    BusinessState,
    CandidateSpec,
    ExperimentConclusion,
    ExperimentCreate,
    ExperimentOutcomeCreate,
    ExperimentProtocol,
    ExperimentResponse,
    ExperimentStatus,
    ExperimentTask,
    ExperimentTaskStatus,
    ExperimentTaskUpdate,
    FinalDecision,
    ModelingAssumptions,
    ProductAction,
)
from app.services.bayesian import BayesianPriorService
from app.services.planning import DecisionPlanningService
from app.services.products import ProductGateway
from app.services.stories import StoryService


class ExperimentNotFoundError(LookupError):
    pass


class ExperimentValidationError(ValueError):
    pass


class ExperimentService:
    def __init__(
        self,
        product_gateway: ProductGateway,
        bayesian: BayesianPriorService,
        planning: DecisionPlanningService,
        stories: StoryService,
    ):
        self.product_gateway = product_gateway
        self.bayesian = bayesian
        self.planning = planning
        self.stories = stories

    def create(self, session: Session, request: ExperimentCreate) -> ExperimentResponse:
        if not request.confirmed:
            raise ExperimentValidationError("User confirmation is required before preparation")
        candidate = session.get(SprintCandidate, request.candidate_id)
        if candidate is None:
            raise ExperimentValidationError("Candidate not found")
        if candidate.decision != FinalDecision.APPROVE.value or candidate.card is None:
            raise ExperimentValidationError("Only an APPROVE candidate can be prepared")
        decision = session.get(DecisionRequest, candidate.decision_id)
        if decision is None:
            raise ExperimentValidationError("Parent decision not found")

        spec = CandidateSpec.model_validate(candidate.spec)
        state = BusinessState.model_validate(decision.business_state)
        modeling_assumptions = ModelingAssumptions.model_validate(
            dict(decision.overrides or {}).get("modeling_assumptions", {})
        )
        product_actions = self.product_gateway.execution_plan(session, spec)
        protocol = self.planning.protocol(
            state,
            spec,
            modeling_assumptions=modeling_assumptions,
        )
        tasks = [
            ExperimentTask(
                task_id=item.step_id,
                title=item.title,
                instruction=item.instruction,
                due_day=item.due_day,
                estimated_cost=item.estimated_cost,
                responsible=item.responsible,
                required=item.step_id in {"audience", "mechanic", "materials", "analytics"},
                status=ExperimentTaskStatus.TODO,
            )
            for item in self.planning.action_plan(
                normalize_business_kind(state.business_kind),
                spec,
                modeling_assumptions,
            )
        ]
        card = dict(candidate.card)
        experiment = Experiment(
            id=f"exp_{uuid4().hex}",
            candidate_id=candidate.id,
            business_id=decision.business_id,
            status=ExperimentStatus.DRAFT.value,
            state_before=dict(decision.business_state),
            action=spec.model_dump(mode="json"),
            forecast=dict(card["simulation"]),
            execution_plan=[item.model_dump(mode="json") for item in tasks],
            product_actions=[item.model_dump(mode="json") for item in product_actions],
            protocol=protocol.model_dump(mode="json"),
            outcome_schema=[item.model_dump(mode="json") for item in protocol.result_fields],
            model_versions=dict(decision.model_versions),
        )
        session.add(experiment)
        session.flush()
        self.stories.sync_experiment(session, experiment, title=spec.title)
        session.commit()
        return self._response(
            experiment,
            None,
            self.bayesian.primary_summary(
                session,
                normalize_business_kind(state.business_kind),
                spec.sprint_id.value,
            ),
        )

    def update_task(
        self,
        session: Session,
        experiment_id: str,
        task_id: str,
        payload: ExperimentTaskUpdate,
    ) -> ExperimentResponse:
        experiment = self._get_row(session, experiment_id)
        if experiment.status not in {
            ExperimentStatus.DRAFT.value,
            ExperimentStatus.PREPARING.value,
            ExperimentStatus.READY.value,
            ExperimentStatus.RUNNING.value,
        }:
            raise ExperimentValidationError("Задачи подготовки уже нельзя изменять")
        tasks = [ExperimentTask.model_validate(item) for item in experiment.execution_plan]
        found = False
        now = datetime.now(UTC)
        for index, task in enumerate(tasks):
            if task.task_id != task_id:
                continue
            if experiment.status == ExperimentStatus.RUNNING.value and (
                task.required or task.task_id in {"launch", "result"}
            ):
                raise ExperimentValidationError("Эту задачу нельзя вручную менять после запуска")
            found = True
            tasks[index] = task.model_copy(
                update={
                    "status": (
                        ExperimentTaskStatus.DONE
                        if payload.completed
                        else ExperimentTaskStatus.TODO
                    ),
                    "completed_at": now if payload.completed else None,
                }
            )
            break
        if not found:
            raise ExperimentValidationError("Task not found")
        required = [item for item in tasks if item.required]
        completed_count = sum(item.status == ExperimentTaskStatus.DONE for item in required)
        if experiment.status != ExperimentStatus.RUNNING.value:
            if required and completed_count == len(required):
                experiment.status = ExperimentStatus.READY.value
            elif completed_count:
                experiment.status = ExperimentStatus.PREPARING.value
            else:
                experiment.status = ExperimentStatus.DRAFT.value
        experiment.execution_plan = [item.model_dump(mode="json") for item in tasks]
        self.stories.sync_experiment(
            session,
            experiment,
            title=str(experiment.action.get("title", "тест")),
        )
        session.commit()
        return self.get(session, experiment_id)

    def launch(self, session: Session, experiment_id: str) -> ExperimentResponse:
        experiment = self._get_row(session, experiment_id)
        tasks = [ExperimentTask.model_validate(item) for item in experiment.execution_plan]
        pending = [
            item.title
            for item in tasks
            if item.required and item.status != ExperimentTaskStatus.DONE
        ]
        if pending:
            raise ExperimentValidationError(
                "Сначала выполните обязательные задачи: " + ", ".join(pending)
            )
        if experiment.status not in {
            ExperimentStatus.READY.value,
            ExperimentStatus.PREPARING.value,
        }:
            raise ExperimentValidationError("Experiment is not ready to launch")
        experiment.status = ExperimentStatus.RUNNING.value
        launched_at = datetime.now(UTC)
        experiment.launched_at = launched_at
        experiment.execution_plan = [
            item.model_copy(
                update={
                    "status": ExperimentTaskStatus.DONE,
                    "completed_at": launched_at,
                }
            ).model_dump(mode="json")
            if item.task_id == "launch"
            else item.model_dump(mode="json")
            for item in tasks
        ]
        self.stories.sync_experiment(
            session,
            experiment,
            title=str(experiment.action.get("title", "тест")),
        )
        session.commit()
        return self.get(session, experiment_id)

    def record_outcome(
        self,
        session: Session,
        experiment_id: str,
        payload: ExperimentOutcomeCreate,
    ) -> ExperimentResponse:
        experiment = self._get_row(session, experiment_id)
        if experiment.status != ExperimentStatus.RUNNING.value:
            raise ExperimentValidationError(
                "Фактический результат можно внести только после подтверждённого запуска"
            )
        actual = self._normalize_outcome(experiment, payload)
        reward = self._reward(experiment.forecast, actual)
        outcome = session.scalar(
            select(ExperimentOutcome).where(ExperimentOutcome.experiment_id == experiment_id)
        )
        if outcome is None:
            outcome = ExperimentOutcome(
                id=f"out_{uuid4().hex}",
                experiment_id=experiment_id,
                actual_outcome=actual,
                state_after=payload.state_after,
                reward=reward,
            )
            session.add(outcome)
        else:
            outcome.actual_outcome = actual
            outcome.state_after = payload.state_after
            outcome.reward = reward

        experiment.status = (
            ExperimentStatus.STOPPED.value
            if payload.stopped_early
            else ExperimentStatus.COMPLETED.value
        )
        experiment.stopped_at = datetime.now(UTC)
        experiment.execution_plan = [
            task.model_copy(
                update={
                    "status": ExperimentTaskStatus.DONE,
                    "completed_at": experiment.stopped_at,
                }
            ).model_dump(mode="json")
            if task.task_id == "result"
            else task.model_dump(mode="json")
            for task in (ExperimentTask.model_validate(item) for item in experiment.execution_plan)
        ]
        session.flush()
        self.bayesian.recompute(session)
        update = self.bayesian.primary_summary(
            session,
            normalize_business_kind(
                str((experiment.state_before or {}).get("business_kind", "horeca"))
            ),
            str((experiment.action or {}).get("sprint_id", "")),
        )
        self.stories.sync_experiment(
            session,
            experiment,
            title=str(experiment.action.get("title", "тест")),
        )
        session.commit()
        return self._response(experiment, outcome, update)

    def get(self, session: Session, experiment_id: str) -> ExperimentResponse:
        experiment = self._get_row(session, experiment_id)
        outcome = session.scalar(
            select(ExperimentOutcome).where(ExperimentOutcome.experiment_id == experiment_id)
        )
        update = self.bayesian.primary_summary(
            session,
            normalize_business_kind(
                str((experiment.state_before or {}).get("business_kind", "horeca"))
            ),
            str((experiment.action or {}).get("sprint_id", "")),
        )
        return self._response(experiment, outcome, update)

    def list_for_business(
        self,
        session: Session,
        business_id: str,
    ) -> list[ExperimentResponse]:
        rows = list(
            session.scalars(
                select(Experiment)
                .where(Experiment.business_id == business_id)
                .order_by(Experiment.started_at.desc())
            )
        )
        return [self.get(session, item.id) for item in rows]

    def export_replay_jsonl(self, session: Session) -> str:
        rows = session.execute(
            select(Experiment, ExperimentOutcome)
            .join(ExperimentOutcome, ExperimentOutcome.experiment_id == Experiment.id)
            .order_by(Experiment.started_at)
        ).all()
        lines: list[str] = []
        for experiment, outcome in rows:
            business_hash = hashlib.sha256(
                f"alfa-liga:{experiment.business_id}".encode()
            ).hexdigest()[:16]
            anonymized_state = dict(experiment.state_before)
            anonymized_state.pop("business_id", None)
            anonymized_state.pop("business_name", None)
            record = {
                "schema_version": "replay-v2",
                "business_hash": business_hash,
                "state": anonymized_state,
                "action": experiment.action,
                "protocol": experiment.protocol,
                "predicted_outcome": experiment.forecast,
                "actual_outcome": outcome.actual_outcome,
                "reward": outcome.reward,
                "model_versions": experiment.model_versions,
                "privacy": {
                    "contains_raw_transactions": False,
                    "contains_personal_data": False,
                },
            }
            lines.append(json.dumps(record, ensure_ascii=False, separators=(",", ":")))
        return "\n".join(lines) + ("\n" if lines else "")

    @staticmethod
    def _normalize_outcome(
        experiment: Experiment,
        payload: ExperimentOutcomeCreate,
    ) -> dict[str, object]:
        raw = payload.model_dump(mode="json", exclude={"state_after"})
        protocol = ExperimentProtocol.model_validate(experiment.protocol)
        baseline = dict(payload.baseline_metrics)
        test = dict(payload.test_metrics)
        control = dict(payload.control_metrics)

        target_delta = payload.actual_target_delta
        if target_delta is None and test:
            metric_id = protocol.primary_metric_id
            test_value = test.get(metric_id)
            control_value = control.get(metric_id, baseline.get(metric_id))
            if test_value is not None and control_value not in {None, 0}:
                target_delta = (float(test_value) - float(control_value)) / abs(
                    float(control_value)
                )

        revenue_delta = payload.actual_revenue_delta
        if revenue_delta is None and test:
            revenue_delta = float(test.get("revenue", 0)) - float(
                control.get("revenue", baseline.get("revenue", 0))
            )

        profit_delta = payload.actual_profit_delta
        if profit_delta is None:
            profit_delta = (
                float(test.get("profit", 0))
                - float(control.get("profit", baseline.get("profit", 0)))
                - float(payload.additional_costs)
            )

        raw["actual_revenue_delta"] = round(float(revenue_delta or 0), 6)
        raw["actual_profit_delta"] = round(float(profit_delta), 6)
        raw["actual_target_delta"] = (
            round(float(target_delta), 8) if target_delta is not None else None
        )
        return raw

    @staticmethod
    def _reward(forecast: dict[str, object], actual: dict[str, object]) -> float:
        predicted = float(forecast.get("expected_profit_delta", 0.0))
        actual_profit = float(actual.get("actual_profit_delta", 0.0))
        scale = max(1_000.0, abs(predicted), abs(actual_profit))
        profit_component = actual_profit / scale
        prediction_error = abs(actual_profit - predicted) / scale
        safety_penalty = 0.25 if bool(actual.get("stopped_early")) and actual_profit < 0 else 0.0
        return round(
            max(-1.0, min(1.0, profit_component - 0.25 * prediction_error - safety_penalty)),
            6,
        )

    @staticmethod
    def _conclusion(
        experiment: Experiment,
        outcome: ExperimentOutcome | None,
    ) -> ExperimentConclusion | None:
        if outcome is None:
            return None
        actual = dict(outcome.actual_outcome)
        profit = float(actual.get("actual_profit_delta", 0))
        target = actual.get("actual_target_delta")
        target_value = float(target) if target is not None else None
        stopped = experiment.status == ExperimentStatus.STOPPED.value
        if stopped or profit < 0:
            verdict = "STOP"
            headline = "Не масштабировать: защитные условия не выполнены"
            explanation = (
                "Тест остановлен или дал отрицательную маржинальную прибыль. "
                "Верните исходные условия и разберите причину потерь."
            )
            next_actions = [
                "Вернуть исходные условия для всей аудитории",
                "Проверить расходы, сегмент и корректность контрольной группы",
                "Сформировать более дешёвую гипотезу перед повторным тестом",
            ]
        elif target_value is not None and target_value >= 0.03 and profit > 0:
            verdict = "SCALE"
            headline = "Эффект подтверждён — масштабируйте поэтапно"
            explanation = (
                "Целевая метрика и маржинальная прибыль выросли относительно контроля. "
                "Расширяйте аудиторию ступенчато, сохраняя guardrail-метрики."
            )
            next_actions = [
                "Расширить механику до 60% аудитории",
                "Сохранить 10% контрольной группы ещё на один цикл",
                "Повторно проверить прибыль и защитные метрики через 7 дней",
            ]
        elif profit > 0:
            verdict = "ITERATE"
            headline = "Экономика положительная, но сигнал KPI слабый"
            explanation = (
                "Тест не разрушил прибыль, однако целевой эффект недостаточно убедителен. "
                "Измените один параметр и повторите ограниченный цикл."
            )
            next_actions = [
                "Не масштабировать на всю аудиторию",
                "Изменить только один параметр предложения",
                "Повторить тест на сопоставимой контрольной группе",
            ]
        else:
            verdict = "CONTINUE"
            headline = "Нужно больше наблюдений"
            explanation = "Данных недостаточно для устойчивого решения о масштабировании."
            next_actions = ["Продолжить сбор до планового срока", "Не менять условия теста"]
        return ExperimentConclusion(
            verdict=verdict,
            headline=headline,
            explanation=explanation,
            economic_effect=profit,
            primary_metric_effect=target_value,
            next_actions=next_actions,
        )

    @staticmethod
    def _get_row(session: Session, experiment_id: str) -> Experiment:
        experiment = session.get(Experiment, experiment_id)
        if experiment is None:
            raise ExperimentNotFoundError(experiment_id)
        return experiment

    def _response(
        self,
        experiment: Experiment,
        outcome: ExperimentOutcome | None,
        bayesian_update: BayesianEffect | None = None,
    ) -> ExperimentResponse:
        protocol = ExperimentProtocol.model_validate(experiment.protocol)
        return ExperimentResponse(
            experiment_id=experiment.id,
            candidate_id=experiment.candidate_id,
            business_id=experiment.business_id,
            status=experiment.status,
            state_before=dict(experiment.state_before),
            action=dict(experiment.action),
            forecast=dict(experiment.forecast),
            execution_plan=[
                ExperimentTask.model_validate(item) for item in experiment.execution_plan
            ],
            product_actions=[
                ProductAction.model_validate(item) for item in experiment.product_actions
            ],
            protocol=protocol,
            outcome_schema=protocol.result_fields,
            model_versions=dict(experiment.model_versions),
            actual_outcome=dict(outcome.actual_outcome) if outcome else None,
            reward=outcome.reward if outcome else None,
            bayesian_update=bayesian_update,
            conclusion=self._conclusion(experiment, outcome),
            started_at=experiment.started_at,
            launched_at=experiment.launched_at,
            stopped_at=experiment.stopped_at,
        )
