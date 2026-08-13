from __future__ import annotations

from copy import deepcopy

from sqlalchemy.orm import Session

from app.industry import (
    COMMON_PARAMETER_SPECS,
    INDUSTRIES,
    PARAMETER_GROUPS,
    normalize_business_kind,
)
from app.schemas import (
    BusinessState,
    IndustryWorkspaceResponse,
    LeaderboardEntry,
    LeagueMission,
    ParameterGroup,
    ScenarioOption,
    SliderParameter,
    WorkspaceMetric,
)
from app.services.business_state import BusinessStateAdapter


class IndustryWorkspaceService:
    def __init__(self, state_adapter: BusinessStateAdapter):
        self.state_adapter = state_adapter

    def build(self, session: Session, business_id: str) -> IndustryWorkspaceResponse:
        state = self.state_adapter.build(session, business_id)
        kind = normalize_business_kind(state.business_kind)
        definition = INDUSTRIES.get(kind, INDUSTRIES["horeca"])
        return IndustryWorkspaceResponse(
            business_id=state.business_id,
            business_name=state.business_name,
            business_kind=kind,
            industry_label=str(definition["label"]),
            industry_short_label=str(definition["short_label"]),
            metrics=self._metrics(state, definition),
            parameter_groups=[ParameterGroup.model_validate(item) for item in PARAMETER_GROUPS],
            parameters=self._parameters(state, definition),
            scenarios=self._scenarios(definition),
            missions=self._missions(definition),
            leaderboard=self._leaderboard(state, definition),
        )

    @staticmethod
    def _metric_value(state: BusinessState, metric_id: str):  # type: ignore[no-untyped-def]
        if metric_id in state.industry_metrics:
            return state.industry_metrics[metric_id]
        return getattr(state, metric_id)

    def _metrics(
        self,
        state: BusinessState,
        definition: dict[str, object],
    ) -> list[WorkspaceMetric]:
        result: list[WorkspaceMetric] = []
        for metric_id, label, value_format, unit, description in definition["metrics"]:  # type: ignore[index,union-attr]
            metric = self._metric_value(state, str(metric_id))
            result.append(
                WorkspaceMetric(
                    metric_id=str(metric_id),
                    label=str(label),
                    value=(float(metric.value) if metric.value is not None else None),
                    format=value_format,
                    unit=str(unit),
                    source=metric.source,
                    confidence=metric.confidence,
                    description=str(description),
                )
            )
        return result

    @staticmethod
    def _parameters(
        state: BusinessState,
        definition: dict[str, object],
    ) -> list[SliderParameter]:
        supported = list(definition["supported_parameters"])  # type: ignore[arg-type]
        ids = [
            *supported,
            "action_budget",
            "duration_days",
            "test_group_pct",
            "control_group_pct",
            "minimum_effect_pct",
            "demand_shift_pct",
            "cost_shift_pct",
            "capacity_buffer_pct",
            "max_budget",
            "max_loss",
            "min_cash_reserve",
        ]
        labels = dict(definition["parameter_labels"])  # type: ignore[arg-type]
        constraints = state.constraints
        result: list[SliderParameter] = []
        for parameter_id in ids:
            raw = deepcopy(COMMON_PARAMETER_SPECS[parameter_id])
            label = labels.get(parameter_id, raw.pop("label", parameter_id))
            if parameter_id in constraints:
                raw["current"] = float(constraints[parameter_id])
                raw["default"] = float(constraints[parameter_id])
            elif parameter_id == "action_budget":
                raw["default"] = min(10_000.0, float(constraints.get("max_budget", 10_000)))
            maximum = float(raw["maximum"])
            maximum = max(maximum, float(raw["default"]), float(raw["current"]))
            raw["maximum"] = maximum
            result.append(
                SliderParameter(
                    parameter_id=parameter_id,
                    label=str(label),
                    read_only=False,
                    **raw,
                )
            )
        return result

    @staticmethod
    def _scenarios(definition: dict[str, object]) -> list[ScenarioOption]:
        result = [
            ScenarioOption(
                scenario_id="AUTO",
                label="Определить по вопросу",
                description="Альфа ИИ извлечёт тип решения из текста.",
                field_ids=[],
                suggested_prompt="Опишите цель бизнеса и ограничение.",
            ),
            ScenarioOption(
                scenario_id="GENERATE",
                label="Подобрать лучшие идеи",
                description="Сравнить безопасные сценарии для этой отрасли.",
                field_ids=[],
                suggested_prompt="Что даст наибольший прирост маржинальной прибыли?",
            ),
        ]
        for scenario_id, label, field_ids in definition["scenarios"]:  # type: ignore[index,union-attr]
            result.append(
                ScenarioOption(
                    scenario_id=str(scenario_id),
                    label=str(label),
                    description=f"Проверить «{label}» на ограниченной группе.",
                    field_ids=list(field_ids),
                    suggested_prompt=f"Проверь сценарий: {str(label).lower()}.",
                )
            )
        result.append(
            ScenarioOption(
                scenario_id="NO_ACTION",
                label="Ничего не менять",
                description="Оценить безопасную базовую линию.",
                field_ids=[],
                suggested_prompt="Оставить текущую стратегию без изменений.",
            )
        )
        return result

    @staticmethod
    def _missions(definition: dict[str, object]) -> list[LeagueMission]:
        result: list[LeagueMission] = []
        for item in definition["missions"]:  # type: ignore[index,union-attr]
            (
                mission_id,
                title,
                description,
                current,
                target,
                value_format,
                reward,
                emoji,
                palette,
            ) = item
            result.append(
                LeagueMission(
                    mission_id=str(mission_id),
                    title=str(title),
                    description=str(description),
                    current=float(current),
                    target=float(target),
                    format=value_format,
                    reward_points=int(reward),
                    status="IN_PROGRESS",
                    emoji=str(emoji),
                    palette=str(palette),
                )
            )
        return result

    @staticmethod
    def _leaderboard(
        state: BusinessState,
        definition: dict[str, object],
    ) -> list[LeaderboardEntry]:
        result = [
            LeaderboardEntry(
                rank=index,
                name=str(name),
                business_label=str(label),
                points=int(points),
                trend=trend,
            )
            for index, (name, label, points, trend) in enumerate(
                definition["leaderboard"],
                start=1,  # type: ignore[arg-type,index]
            )
        ]
        result.append(
            LeaderboardEntry(
                rank=14,
                name=state.business_name,
                business_label=str(definition["short_label"]),
                points=108,
                trend="UP",
                is_current=True,
            )
        )
        return result
