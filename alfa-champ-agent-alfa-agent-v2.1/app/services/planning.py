from __future__ import annotations

from math import ceil

from app.industry import (
    INDUSTRIES,
    METRIC_LABELS,
    SPRINT_COPY,
    normalize_business_kind,
)
from app.schemas import (
    ActionPlanStep,
    BusinessState,
    CandidateSpec,
    DataCollectionTask,
    DataReadiness,
    DataReadinessCheck,
    DataSource,
    DecisionCard,
    DecisionRecommendation,
    ExperimentMetricField,
    ExperimentProtocol,
    ModelingAssumptions,
    ReadinessStatus,
)


class DecisionPlanningService:
    def readiness(self, state: BusinessState) -> DataReadiness:
        checks: list[DataReadinessCheck] = []
        core = [
            ("revenue", "Выручка", state.revenue),
            ("contribution_margin", "Маржинальная прибыль", state.contribution_margin),
            ("cash_balance", "Остаток и резерв", state.cash_balance),
            ("repeat_rate", "Повторные клиенты", state.repeat_rate),
            ("data_coverage", "Покрытие данных", state.data_coverage),
        ]
        for metric_id, label, metric in core:
            if metric.is_missing:
                check_status = "MISSING"
                explanation = "Значение отсутствует и ограничивает безопасный расчёт."
            elif metric.source == DataSource.SYNTHETIC:
                check_status = "ESTIMATED"
                explanation = (
                    "Использован воспроизводимый demo-baseline; замените реальными данными."
                )
            else:
                check_status = "READY"
                explanation = "Показатель доступен для расчёта."
            checks.append(
                DataReadinessCheck(
                    metric_id=metric_id,
                    label=label,
                    status=check_status,
                    source=metric.source,
                    confidence=metric.confidence,
                    observed_at=metric.observed_at,
                    explanation=explanation,
                )
            )

        task_copy = {
            "unit_cost": (
                "Добавить себестоимость",
                "Загрузите закупочную стоимость или расход материалов минимум за 14 дней.",
            ),
            "cash_balance": (
                "Подтвердить денежный резерв",
                "Укажите доступный остаток и сумму, которую нельзя расходовать.",
            ),
            "peer_repeat_rate": (
                "Выбрать peer-когорту",
                "Уточните город, формат и размер бизнеса для корректного сравнения.",
            ),
            "marketing_attribution": (
                "Разметить источник продаж",
                "Добавьте UTM/промокод для теста, чтобы отделить эффект от обычных продаж.",
            ),
        }
        tasks = [
            DataCollectionTask(
                task_id=f"data-{name}",
                title=task_copy.get(name, (f"Добавить {name}", "Уточните показатель."))[0],
                instruction=task_copy.get(
                    name, (f"Добавить {name}", "Уточните показатель в профиле бизнеса.")
                )[1],
                required=name in {"unit_cost", "cash_balance"},
            )
            for name in state.missing_fields
        ]
        coverage = float(state.data_coverage.value or 0)
        blocking = any(item.required for item in tasks) or coverage < 0.75
        if blocking:
            readiness_status = ReadinessStatus.BLOCKED
            summary = "Сначала заполните обязательные данные — безопасный запуск пока невозможен."
        elif tasks or any(item.status == "ESTIMATED" for item in checks):
            readiness_status = ReadinessStatus.LIMITED
            summary = "Моделирование доступно, но точность ограничена demo-данными или атрибуцией."
        else:
            readiness_status = ReadinessStatus.READY
            summary = "Ключевые данные готовы: можно собирать и запускать ограниченный тест."
        return DataReadiness(
            status=readiness_status,
            coverage=coverage,
            window_label=(
                f"{state.window_start.strftime('%d.%m.%Y')} — "
                f"{state.window_end.strftime('%d.%m.%Y')}"
            ),
            summary=summary,
            checks=checks,
            required_actions=tasks,
        )

    def recommendation(
        self,
        state: BusinessState,
        cards: list[DecisionCard],
        specs: dict[str, CandidateSpec],
        modeling_assumptions: ModelingAssumptions | None = None,
    ) -> DecisionRecommendation | None:
        if not cards:
            return None
        card = cards[0]
        spec = specs[card.candidate_id]
        kind = normalize_business_kind(state.business_kind)
        metric_id = self._primary_metric_id(kind, spec)
        metric_label = METRIC_LABELS[kind].get(metric_id, metric_id.replace("_", " "))
        assumptions = modeling_assumptions or ModelingAssumptions()
        protocol = self.protocol(state, spec, metric_id, metric_label, assumptions)
        plan = self.action_plan(kind, spec, assumptions)
        expected = card.expected_financial_effect
        probability = card.kpi_success_probability
        why = [
            "Это лучший вариант по сочетанию прибыли, риска, стоимости и релевантности данных.",
            (
                f"Monte Carlo даёт {probability:.0%} вероятности достичь KPI; "
                f"ожидаемая маржинальная прибыль {expected:,.0f} ₽."
            ).replace(",", " "),
            "Тест обратим, ограничен по бюджету и имеет заранее заданные stop-loss условия.",
        ]
        if card.evidence:
            why.append(
                f"Рекомендацию поддерживают {len(card.evidence)} релевантных материала из RAG."
            )
        if expected > 0 and card.budget > 0:
            payback_days = max(1, ceil(card.duration_days * card.budget / expected))
            payback_label = f"около {min(payback_days, 90)} дней при подтверждении прогноза"
        elif card.budget == 0 and expected >= 0:
            payback_label = "дополнительный бюджет не требуется"
        else:
            payback_label = "окупаемость не подтверждена — только ограниченный тест"
        return DecisionRecommendation(
            candidate_id=card.candidate_id,
            headline=f"Рекомендуем: {card.name}",
            executive_summary=(
                f"Начните с ограниченного теста на {card.duration_days} дней. "
                f"Бюджет — до {card.budget:,.0f} ₽, ожидаемый эффект — "
                f"{expected:,.0f} ₽ маржинальной прибыли."
            ).replace(",", " "),
            why_this_option=why,
            expected_effect=expected,
            success_probability=probability,
            cvar10_loss=card.cvar10_loss,
            worst_case_loss=card.worst_case_loss,
            budget=card.budget,
            duration_days=card.duration_days,
            payback_label=payback_label,
            action_plan=plan,
            protocol=protocol,
            alternative_candidate_ids=[item.candidate_id for item in cards[1:]],
        )

    def action_plan(
        self,
        kind: str,
        spec: CandidateSpec,
        modeling_assumptions: ModelingAssumptions | None = None,
    ) -> list[ActionPlanStep]:
        assumptions = modeling_assumptions or ModelingAssumptions()
        copy = SPRINT_COPY.get(kind, {}).get(
            spec.sprint_id.value,
            {
                "audience": "подходящая аудитория",
                "mechanic": "настроить действие только для тестовой группы",
            },
        )
        budget = float(spec.budget)
        return [
            ActionPlanStep(
                step_id="audience",
                title="Зафиксировать аудиторию",
                instruction=(
                    f"Выберите сегмент «{copy['audience']}» и случайно распределите "
                    f"{assumptions.test_group_pct:.0f}% в тест, "
                    f"{assumptions.control_group_pct:.0f}% в контроль."
                ),
                due_day=0,
                estimated_cost=0,
                responsible="Владелец",
            ),
            ActionPlanStep(
                step_id="mechanic",
                title="Настроить механику",
                instruction=f"В тестовой группе нужно {copy['mechanic']}.",
                due_day=1,
                estimated_cost=round(budget * 0.15, 2),
                responsible="Операционный менеджер",
            ),
            ActionPlanStep(
                step_id="materials",
                title="Подготовить коммуникацию",
                instruction="Создайте один оффер без параллельных изменений цены или креатива.",
                due_day=1,
                estimated_cost=round(budget * 0.10, 2),
                responsible="Маркетинг",
            ),
            ActionPlanStep(
                step_id="analytics",
                title="Проверить измерение",
                instruction=(
                    "Сохраните baseline, включите промокод/UTM и убедитесь, что тестовая "
                    "и контрольная группы считаются раздельно."
                ),
                due_day=1,
                estimated_cost=0,
                responsible="Аналитик",
            ),
            ActionPlanStep(
                step_id="launch",
                title="Подтвердить запуск",
                instruction="Запускайте только после выполнения предыдущих обязательных задач.",
                due_day=2,
                estimated_cost=round(budget * 0.75, 2),
                responsible="Владелец",
            ),
            ActionPlanStep(
                step_id="monitor",
                title="Контролировать stop-loss",
                instruction=(
                    "Ежедневно проверяйте прибыль и защитные метрики; "
                    "при нарушении остановите тест."
                ),
                due_day=max(3, spec.duration_days // 2),
                estimated_cost=0,
                responsible="Аналитик",
            ),
            ActionPlanStep(
                step_id="result",
                title="Зафиксировать результат",
                instruction=(
                    "Внесите показатели тестовой и контрольной групп и дополнительные расходы."
                ),
                due_day=spec.duration_days,
                estimated_cost=0,
                responsible="Владелец",
            ),
        ]

    def protocol(
        self,
        state: BusinessState,
        spec: CandidateSpec,
        metric_id: str | None = None,
        metric_label: str | None = None,
        modeling_assumptions: ModelingAssumptions | None = None,
    ) -> ExperimentProtocol:
        assumptions = modeling_assumptions or ModelingAssumptions()
        kind = normalize_business_kind(state.business_kind)
        metric_id = metric_id or self._primary_metric_id(kind, spec)
        metric_label = metric_label or METRIC_LABELS[kind].get(metric_id, metric_id)
        result_fields = self._result_fields(kind, metric_id, metric_label)
        baseline = self._baseline(state, metric_id)
        success_direction = "ниже" if spec.target_delta < 0 else "выше"
        return ExperimentProtocol(
            hypothesis=spec.hypothesis,
            duration_days=spec.duration_days,
            budget=spec.budget,
            primary_metric_id=metric_id,
            primary_metric_label=metric_label,
            baseline_display=baseline,
            success_criterion=(
                f"{metric_label.capitalize()} {success_direction} контроля минимум на "
                f"{max(abs(spec.target_delta) * 100, assumptions.minimum_effect_pct):.1f}% "
                "при положительной "
                "маржинальной прибыли."
            ),
            test_group=(
                f"{assumptions.test_group_pct:.0f}% подходящей аудитории; "
                "только выбранное изменение"
            ),
            control_group=(
                f"{assumptions.control_group_pct:.0f}% аудитории; "
                "текущие условия без изменений"
            ),
            guardrails=[
                "Маржинальная прибыль не ниже нуля",
                "Дополнительные расходы не выше согласованного бюджета",
                "Не ухудшать отраслевые защитные метрики",
            ],
            stop_conditions=spec.stop_conditions,
            result_fields=result_fields,
        )

    @staticmethod
    def _primary_metric_id(kind: str, spec: CandidateSpec) -> str:
        contextual = {
            "ecommerce": {
                "MICRO_AD_TEST": "conversion_rate",
                "REPEAT_BONUS": "repeat_rate",
                "PRODUCT_BUNDLE": "average_ticket",
                "PRICE_CHANGE": "contribution_margin",
            },
            "beauty": {
                "MICRO_AD_TEST": "master_utilization",
                "REPEAT_BONUS": "rebooking_rate",
                "PRODUCT_BUNDLE": "average_ticket",
                "PRICE_CHANGE": "contribution_margin",
                "OPENING_HOURS_CHANGE": "master_utilization",
            },
        }
        return contextual.get(kind, {}).get(spec.sprint_id.value, spec.target_metric)

    @staticmethod
    def _result_fields(
        kind: str,
        primary_metric_id: str,
        primary_metric_label: str,
    ) -> list[ExperimentMetricField]:
        raw = list(INDUSTRIES[kind]["result_fields"])
        if primary_metric_id not in {str(item[0]) for item in raw}:
            raw.append((primary_metric_id, primary_metric_label, "%", "PRIMARY"))
        result: list[ExperimentMetricField] = []
        for metric_id, label, unit, role in raw:
            resolved_role = role
            if role == "PRIMARY" and metric_id != primary_metric_id:
                resolved_role = "GUARDRAIL"
            if metric_id == primary_metric_id:
                resolved_role = "PRIMARY"
            result.append(
                ExperimentMetricField(
                    metric_id=str(metric_id),
                    label=str(label),
                    unit=str(unit),
                    role=resolved_role,
                    required=metric_id in {"revenue", "profit", primary_metric_id},
                )
            )
        return result

    @staticmethod
    def _baseline(state: BusinessState, metric_id: str) -> str:
        aliases = {"new_transactions": "transaction_count", "profit": "contribution_margin"}
        resolved = aliases.get(metric_id, metric_id)
        metric = state.industry_metrics.get(resolved) or getattr(state, resolved, None)
        if metric is None or metric.value is None:
            return "нужно зафиксировать перед запуском"
        value = float(metric.value)
        if "rate" in resolved or resolved in {
            "utilization",
            "morning_utilization",
            "contribution_margin",
            "master_utilization",
        }:
            return f"{value * 100:.1f}%"
        if resolved in {"revenue", "average_ticket", "cash_balance"}:
            return f"{value:,.0f} ₽".replace(",", " ")
        return f"{value:,.1f}".replace(",", " ")
