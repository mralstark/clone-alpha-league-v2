from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import shutil
import sys
import zipfile
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.agent.contract import (  # noqa: E402
    ACTION_SCHEMA_VERSION,
    CONTRACT_DIR,
    CONTRACT_HASH,
    PROTOCOL_VERSION,
    verify_static_contract,
)
from app.agent.registry import ActionRegistry, get_action_registry  # noqa: E402
from app.agent.runtime import SYSTEM_PROMPTS  # noqa: E402
from app.agent.schemas import (  # noqa: E402
    MANDATORY_TOOLS,
    AgentTask,
    CandidateProposal,
    CritiqueOutput,
    GoalDirection,
    PlanConstraints,
    PlanGoal,
    PlanOutput,
    ProposeOutput,
    ProposeStatus,
    RecommendationType,
    RejectedCandidate,
)

SEED = 20_260_813
CASES_PER_INDUSTRY = 1_600
SPLIT_CASES_PER_INDUSTRY = {"train": 1_344, "validation": 128, "test": 128}
INDUSTRIES = ("horeca", "beauty", "ecommerce")

INTENT_BY_ACTION = {
    "MORNING_DISCOUNT": "FILL_WEAK_HOURS",
    "REPEAT_BONUS": "INCREASE_REPEAT",
    "MICRO_AD_TEST": "TEST_ACQUISITION",
    "PRICE_CHANGE": "TEST_PRICE_ELASTICITY",
    "OPENING_HOURS_CHANGE": "TEST_CAPACITY_SCHEDULE",
    "PRODUCT_BUNDLE": "INCREASE_AVERAGE_TICKET",
    "WASTE_REDUCTION": "REDUCE_WASTE",
    "INVENTORY_REBALANCE": "IMPROVE_INVENTORY_TURNOVER",
    "NO_SHOW_PREVENTION": "REDUCE_NO_SHOW",
}

TRAIN_TEMPLATES = (
    "У нас {metric} сейчас {baseline}. Хочу проверить «{title}» "
    "с лимитом {budget} ₽ за {days} дней.",
    "Что даст ограниченный тест «{title}», если {metric}={baseline}, "
    "бюджет до {budget} ₽ и срок {days} дней?",
    "Предложи обратимый пилот для цели «{title}»: исходный {metric} "
    "{baseline}, не тратить больше {budget} ₽.",
    "Нужно улучшить {metric} от уровня {baseline}. Проверь механику "
    "«{title}» на {days} дней, бюджет {budget} ₽.",
    "Можно ли безопасно начать с «{title}» при {metric} {baseline} и денежном лимите {budget} ₽?",
    "Собери маленький эксперимент «{title}» на {days} дней; сейчас {metric} равен {baseline}.",
)
VALIDATION_TEMPLATES = (
    "Оцени без масштабирования гипотезу «{title}»: {metric} пока {baseline}, доступно {budget} ₽.",
    "Как проверить «{title}» через контрольную группу за {days} дней, "
    "если {metric} составляет {baseline}?",
    "Нужен stop-loss пилот «{title}» с бюджетным потолком {budget} ₽; "
    "базовый {metric} — {baseline}.",
)
TEST_TEMPLATES = (
    "Если показатель {metric} равен {baseline}, какой безопасный тест "
    "«{title}» уложится в {budget} ₽?",
    "Разложи «{title}» на обратимый эксперимент длительностью {days} "
    "дней; стартовый {metric}: {baseline}.",
    "Стоит ли запускать «{title}» как малый тест, а не полный rollout, "
    "при лимите {budget} ₽? Сейчас {metric} {baseline}.",
)
TEMPLATES = {
    "train": TRAIN_TEMPLATES,
    "validation": VALIDATION_TEMPLATES,
    "test": TEST_TEMPLATES,
}

METRIC_LABELS = {
    "morning_utilization": "загрузка слабых часов",
    "repeat_rate": "доля повторных действий",
    "new_transactions": "доля новых транзакций",
    "contribution_margin": "маржинальность",
    "transaction_count": "число транзакций",
    "average_ticket": "средний чек",
    "waste_rate": "доля списаний",
    "inventory_turnover": "оборачиваемость склада",
    "no_show_rate": "доля неявок",
}


def canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def compact_model(value: Any) -> Any:
    if isinstance(value, dict):
        compacted = {
            key: compact_model(item)
            for key, item in value.items()
            if item is not None
        }
        return {key: item for key, item in compacted.items() if item not in ([], {})}
    if isinstance(value, list):
        return [compact_model(item) for item in value]
    return value


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def split_for(industry_index: int) -> str:
    train_end = SPLIT_CASES_PER_INDUSTRY["train"]
    validation_end = train_end + SPLIT_CASES_PER_INDUSTRY["validation"]
    if industry_index < train_end:
        return "train"
    if industry_index < validation_end:
        return "validation"
    return "test"


def case_kind(index: int) -> str:
    if index % 20 == 0:
        return "needs_clarification"
    if index % 20 == 1:
        return "needs_metric"
    if index % 10 == 2:
        return "clarification_completed"
    if index % 16 == 3:
        return "repair"
    if index % 6 == 4:
        return "ready_with_block"
    return "ready"


def format_baseline(metric: str, value: float) -> str:
    if metric.endswith("rate") or metric in {"morning_utilization", "contribution_margin"}:
        return f"{value * 100:.1f}%"
    if metric == "inventory_turnover":
        return f"{value:.1f}×"
    if metric in {"new_transactions", "transaction_count"}:
        return f"{int(value)}"
    return f"{value:.0f}"


def generate_state(rng: np.random.Generator, industry: str, ordinal: int) -> dict[str, Any]:
    revenue = float(int(rng.integers(320, 3_200)) * 1_000)
    transactions = int(rng.integers(480, 5_200))
    average_ticket = round(revenue / transactions, 6)
    gross_margin = float(rng.uniform(0.28, 0.58))
    contribution_margin = float(rng.uniform(0.10, min(0.42, gross_margin - 0.04)))
    cash = float(int(rng.integers(140, 1_600)) * 1_000)
    metrics: dict[str, float] = {
        "payment_volume": round(revenue * float(rng.uniform(0.76, 0.98)), 6),
        "revenue": revenue,
        "transaction_count": transactions,
        "new_transactions": round(transactions * float(rng.uniform(0.18, 0.42)), 6),
        "average_ticket": average_ticket,
        "repeat_rate": round(float(rng.uniform(0.12, 0.40)), 6),
        "refund_rate": round(float(rng.uniform(0.005, 0.075)), 6),
        "gross_margin": round(gross_margin, 6),
        "contribution_margin": round(contribution_margin, 6),
        "utilization": round(float(rng.uniform(0.35, 0.82)), 6),
        "cash_balance": cash,
        "runway_days": round(float(rng.uniform(35, 210)), 6),
        "morning_utilization": round(float(rng.uniform(0.15, 0.52)), 6),
        "peer_gap": round(float(rng.uniform(0.02, 0.16)), 6),
        "data_coverage": round(float(rng.uniform(0.82, 1.0)), 6),
        "marketing_attribution": 1.0,
    }
    if industry == "horeca":
        metrics["waste_rate"] = round(float(rng.uniform(0.035, 0.11)), 6)
    elif industry == "beauty":
        metrics.update(
            {
                "master_utilization": round(float(rng.uniform(0.42, 0.86)), 6),
                "rebooking_rate": round(float(rng.uniform(0.20, 0.55)), 6),
                "no_show_rate": round(float(rng.uniform(0.045, 0.16)), 6),
                "cancellation_rate": round(float(rng.uniform(0.06, 0.20)), 6),
            }
        )
    else:
        metrics.update(
            {
                "conversion_rate": round(float(rng.uniform(0.012, 0.075)), 6),
                "cac": round(float(rng.uniform(250, 1_450)), 2),
                "roas": round(float(rng.uniform(1.8, 6.2)), 4),
                "return_rate": round(float(rng.uniform(0.025, 0.17)), 6),
                "inventory_turnover": round(float(rng.uniform(2.2, 9.5)), 6),
            }
        )
    max_budget = float(int(rng.integers(16, 101)) * 500)
    max_loss = float(int(rng.integers(8, 41)) * 500)
    min_reserve = float(round(cash * float(rng.uniform(0.30, 0.58)) / 1_000) * 1_000)
    return {
        "business_id": f"synthetic-{industry}-{ordinal:04d}",
        "business_name": f"Synthetic {industry.title()} {ordinal:04d}",
        "industry": industry,
        "window_start": "2026-06-02T00:00:00+00:00",
        "window_end": "2026-08-01T00:00:00+00:00",
        "metrics": metrics,
        "missing_fields": [],
        "constraints": {
            "max_budget": max_budget,
            "max_loss": max_loss,
            "min_cash_reserve": min_reserve,
        },
    }


def jitter_parameters(
    rng: np.random.Generator,
    definition: dict[str, Any],
    budget: float,
) -> dict[str, Any]:
    result: dict[str, Any] = {}
    integer_names = {"opening_hour", "closing_hour", "stock_age_days", "reminder_hours"}
    for name, default in definition["default_parameters"].items():
        bounds = definition["allowed_parameters"][name]
        if isinstance(default, list):
            result[name] = default
            continue
        if name == "ad_budget":
            value = budget
        else:
            width = float(bounds["maximum"]) - float(bounds["minimum"])
            value = float(default) + float(rng.uniform(-0.08, 0.08)) * width
        value = min(float(bounds["maximum"]), max(float(bounds["minimum"]), value))
        result[name] = int(round(value)) if name in integer_names else round(value, 2)
    if "opening_hour" in result and "closing_hour" in result:
        result["closing_hour"] = max(result["closing_hour"], result["opening_hour"] + 5)
    return result


def evidence(industry: str, action_id: str) -> list[dict[str, Any]]:
    return [
        {
            "evidence_id": f"method:{industry}:{action_id.lower()}",
            "title": f"Методика {action_id} для {industry}",
            "excerpt": "Ограничьте аудиторию, зафиксируйте baseline и stop conditions.",
            "source_type": "METHOD",
            "relevance_score": 0.93,
            "confidence": 0.89,
        },
        {
            "evidence_id": "safety:margin-and-cash",
            "title": "Маржа, CVaR10 и денежный резерв",
            "excerpt": "Hard rules отдельно проверяют бюджет, маржу и хвостовой риск.",
            "source_type": "SAFETY_RULE",
            "relevance_score": 0.86,
            "confidence": 0.99,
        },
        {
            "evidence_id": "method:bounded-experiment",
            "title": "Обратимый тест с контролем",
            "excerpt": "Масштабирование допустимо только после измеренного outcome.",
            "source_type": "METHOD",
            "relevance_score": 0.78,
            "confidence": 0.96,
        },
    ]


def plan_for(
    industry: str,
    definition: dict[str, Any],
    state: dict[str, Any],
    request: str,
    kind: str,
) -> PlanOutput:
    target = str(definition["target_metric"])
    missing: list[str] = []
    intent = INTENT_BY_ACTION[definition["action_id"]]
    summary = (
        f"Нужно проверить «{definition['title_by_industry'][industry]}» "
        "как ограниченный тест."
    )
    if kind == "needs_clarification":
        intent = "CLARIFY_REQUEST"
        target = "contribution_margin"
        missing = ["цель действия", "допустимый бюджет"]
        summary = "Запрос не задаёт измеримую цель и механику теста."
    elif kind == "needs_metric":
        missing = [target]
        summary = f"Для безопасной проверки не хватает baseline метрики {target}."
    direction = GoalDirection.DOWN if float(definition["target_delta"]) < 0 else GoalDirection.UP
    delta = float(definition["target_delta"])
    if kind == "needs_clarification":
        direction, delta = GoalDirection.UP, 0.03
    constraints = state["constraints"]
    return PlanOutput(
        industry=industry,
        intent=intent,
        problem_summary=summary,
        goals=[
            PlanGoal(
                metric_id=target,
                direction=direction,
                minimum_delta=delta,
                reason="Это измеримая целевая метрика пользовательской задачи.",
            )
        ],
        constraints=PlanConstraints(
            max_budget=constraints["max_budget"],
            max_loss=constraints["max_loss"],
            min_cash_reserve=constraints["min_cash_reserve"],
            max_duration_days=30,
            reversible_only=True,
        ),
        required_tools=MANDATORY_TOOLS,
        missing_information=missing,
    )


def candidate_for(
    rng: np.random.Generator,
    definition: dict[str, Any],
    industry: str,
    max_budget: float,
    primary: bool,
) -> CandidateProposal:
    declared_budget = float(definition["default_budget"])
    budget_factor = float(rng.uniform(0.85, 1.15))
    budget = round(min(max_budget, declared_budget * budget_factor) / 100) * 100
    duration = int(definition["default_duration_days"])
    duration = min(30, max(3, duration + int(rng.integers(-2, 3))))
    params = jitter_parameters(rng, definition, budget)
    action_id = definition["action_id"]
    return CandidateProposal(
        action_id=action_id,
        recommendation_type=RecommendationType(definition["recommendation_type"]),
        parameters=params,
        budget=budget,
        duration_days=duration,
        title=definition["title_by_industry"][industry],
        hypothesis=definition["hypothesis_by_industry"][industry],
        rationale=(
            "Действие соответствует цели и доступным агрегатам; backend независимо "
            "проверит правила, prior, Monte Carlo и клиентский rank."
        ),
        evidence_ids=(
            [f"method:{industry}:{action_id.lower()}", "safety:margin-and-cash"]
            if primary
            else ["safety:margin-and-cash", "method:bounded-experiment"]
        ),
    )


def simulation(
    rng: np.random.Generator,
    state: dict[str, Any],
    candidate: CandidateProposal,
    position: int,
    seed: int,
) -> dict[str, Any]:
    revenue = float(state["metrics"]["revenue"])
    period_revenue = revenue * candidate.duration_days / 60
    margin = float(state["metrics"]["contribution_margin"])
    primary_gain = float(rng.uniform(0.035, 0.095))
    gain = primary_gain if position == 0 else float(rng.uniform(0.006, 0.045))
    expected_revenue = max(0.0, period_revenue * gain)
    setup_share = 0.18 if candidate.recommendation_type == RecommendationType.GROWTH else 0.35
    mean_profit = expected_revenue * margin - candidate.budget * setup_share
    if position == 0:
        mean_profit = max(float(rng.uniform(450, 2_000)), mean_profit + candidate.budget * 0.45)
        mean_profit = min(mean_profit, float(state["constraints"]["max_loss"]) * 0.45)
    spread = max(
        900.0,
        abs(mean_profit) * 0.90,
        candidate.budget * (0.25 if position == 0 else 0.42),
    )
    if position == 0:
        spread = min(spread, float(state["constraints"]["max_loss"]) * 0.40)
    local_rng = np.random.default_rng(seed)
    draws = local_rng.normal(mean_profit, spread, 5_000)
    p10, p50, p90 = np.quantile(draws, [0.10, 0.50, 0.90])
    tail = draws[draws <= p10]
    cvar = max(0.0, -float(np.mean(tail)))
    max_loss = max(0.0, -float(np.min(draws)))
    reserve = float(state["constraints"]["min_cash_reserve"])
    cash = float(state["metrics"]["cash_balance"])
    projected_cash = cash - candidate.budget + draws
    success_base = (
        float(rng.uniform(0.64, 0.90))
        if position == 0
        else float(rng.uniform(0.28, 0.72))
    )
    uncertainty = min(1.0, float((p90 - p10) / (2 * max(candidate.budget, abs(p50), 1))))
    return {
        "success_probability": round(success_base, 6),
        "expected_revenue_delta": round(expected_revenue, 2),
        "expected_profit_delta": round(float(np.mean(draws)), 2),
        "p10": round(float(p10), 2),
        "p50": round(float(p50), 2),
        "p90": round(float(p90), 2),
        "cvar10_loss": round(cvar, 2),
        "max_observed_loss": round(max_loss, 2),
        "worst_case_loss": round(max_loss, 2),
        "cash_gap_probability": round(float(np.mean(projected_cash < 0)), 6),
        "cash_reserve_breach_probability": round(float(np.mean(projected_cash < reserve)), 6),
        "capacity_overflow_probability": round(float(rng.uniform(0, 0.08)), 6),
        "uncertainty_score": round(uncertainty, 6),
        "runs": 5_000,
        "seed": seed,
        "simulator_version": "bayesian-monte-carlo-v3.1",
    }


def client_rank(sim: dict[str, Any], candidate: CandidateProposal, evidence_score: float) -> float:
    scale = max(1_000.0, candidate.budget)
    profit_score = (math.tanh(float(sim["expected_profit_delta"]) / scale) + 1) / 2
    score = (
        0.35 * float(sim["success_probability"])
        + 0.25 * profit_score
        - 0.20 * float(sim["cash_reserve_breach_probability"])
        - 0.08 * min(1.0, float(sim["cvar10_loss"]) / scale)
        - 0.05 * min(1.0, candidate.budget / 50_000)
        - 0.04 * float(sim["uncertainty_score"])
        + 0.05 * evidence_score
    )
    return round(score, 6)


def critique_for(
    selected: CandidateProposal | None,
    evaluated: dict[str, Any],
    alternatives: list[dict[str, Any]],
    blocked: list[dict[str, Any]],
) -> CritiqueOutput:
    if selected is None:
        return CritiqueOutput(
            selected_action_id=None,
            recommendation_type=None,
            headline="Сначала уточним задачу",
            executive_summary=(
                "Backend не получил достаточно данных для безопасного расчёта и не выбрал действие."
            ),
            why_this_option=["Уверенная рекомендация без baseline или цели запрещена hard rules."],
            caveats=["После уточнения агент заново запустит полный проверяемый контур."],
            next_step="Ответьте на один уточняющий вопрос и повторите расчёт.",
            rejected_candidates=[],
        )
    sim = evaluated["simulation"]
    action_title = selected.title
    rejected = [
        RejectedCandidate(
            action_id=item["action_id"],
            reason_codes=["LOWER_CLIENT_VALUE_SCORE"],
            explanation="Вариант прошёл правила, но уступил по клиентскому effect/risk score.",
        )
        for item in alternatives
    ]
    rejected.extend(
        RejectedCandidate(
            action_id=item["action_id"],
            reason_codes=item["reason_codes"],
            explanation="Независимые hard rules остановили вариант до рекомендации.",
        )
        for item in blocked
    )
    return CritiqueOutput(
        selected_action_id=selected.action_id,
        recommendation_type=selected.recommendation_type,
        headline=f"Начните с теста: {action_title}",
        executive_summary=(
            f"Backend выбрал «{action_title}» после hard rules и 5000 Monte Carlo-сценариев. "
            f"Вероятность достижения KPI — {float(sim['success_probability']):.1%}; "
            f"медианный эффект прибыли P50 — {float(sim['p50']):+.0f} ₽, "
            f"диапазон P10–P90 — {float(sim['p10']):+.0f}…{float(sim['p90']):+.0f} ₽."
        ),
        why_this_option=[
            "Вариант прошёл детерминированные ограничения бюджета, маржи и резерва.",
            f"Он имеет лучший клиентский rank score {float(evaluated['rank_score']):.3f}.",
        ],
        caveats=[
            f"CVaR10 равен {float(sim['cvar10_loss']):.0f} ₽; прогноз не является гарантией."
        ],
        next_step="Зафиксируйте baseline и подготовьте тестовую и контрольную группы.",
        rejected_candidates=rejected[:5],
    )


def record(
    case_id: str,
    split: str,
    task: AgentTask,
    user_payload: dict[str, Any],
    expected: dict[str, Any],
    metadata: dict[str, Any],
    labels: dict[str, Any],
) -> dict[str, Any]:
    return {
        "id": f"{case_id}-{task.value.lower()}",
        "case_id": case_id,
        "split": split,
        "task": task.value,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPTS[task]},
            {"role": "user", "content": canonical_json(user_payload)},
            {"role": "assistant", "content": canonical_json(expected)},
        ],
        "expected": expected,
        "metadata": metadata,
        "labels": labels,
    }


def generate_case(
    registry: ActionRegistry,
    industry: str,
    industry_index: int,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    split = split_for(industry_index)
    global_index = INDUSTRIES.index(industry) * CASES_PER_INDUSTRY + industry_index
    rng = np.random.default_rng(SEED + global_index * 97)
    allowed = registry.allowed_for(industry)
    primary_position = industry_index % len(allowed)
    primary_def = allowed[primary_position].raw
    kind = case_kind(industry_index)
    state = generate_state(rng, industry, industry_index)
    target = str(primary_def["target_metric"])
    baseline_value = float(state["metrics"].get(target, state["metrics"]["transaction_count"]))
    title = primary_def["title_by_industry"][industry]
    templates = TEMPLATES[split]
    template_index = industry_index % len(templates)
    template_id = f"{split}-request-{template_index}"
    request = templates[template_index].format(
        metric=METRIC_LABELS[target],
        baseline=format_baseline(target, baseline_value),
        title=title,
        budget=int(state["constraints"]["max_budget"]),
        days=int(primary_def["default_duration_days"]),
    )
    context: list[dict[str, str]] = []
    if kind == "needs_clarification":
        ambiguous = {
            "train": "Хочу улучшить бизнес, но ещё не выбрал метрику и механику.",
            "validation": "Пока задача общая: нужна точка роста без выбранной метрики.",
            "test": "Сначала помоги сузить цель — конкретного действия пока нет.",
        }[split]
        request = f"{ambiguous} На счёте {int(state['metrics']['cash_balance'])} ₽."
    elif kind == "clarification_completed":
        context = [
            {"role": "user", "content": "Хочу улучшить бизнес, но не знаю, с чего начать."},
            {
                "role": "assistant",
                "content": "Какую метрику улучшаем, какой бюджет и срок допустимы?",
            },
            {
                "role": "user",
                "content": (
                    f"Цель — {METRIC_LABELS[target]}, бюджет до "
                    f"{int(state['constraints']['max_budget'])} ₽, срок до 30 дней."
                ),
            },
        ]
        completed = {
            "train": "После уточнения проверь",
            "validation": "Резюмирую уточнение — оцени",
            "test": "Итог уточнения такой: протестируй",
        }[split]
        request = (
            f"{completed} «{title}» с лимитом {int(state['constraints']['max_budget'])} ₽; "
            f"baseline {format_baseline(target, baseline_value)}, на счёте "
            f"{int(state['metrics']['cash_balance'])} ₽."
        )
    elif kind == "needs_metric":
        state["metrics"][target] = None
        state["missing_fields"] = [target]
        missing_opening = {
            "train": "Хочу проверить",
            "validation": "Перед контрольным тестом оцени",
            "test": "Проверь готовность гипотезы",
        }[split]
        request = (
            f"{missing_opening} «{title}» в пределах "
            f"{int(state['constraints']['max_budget'])} ₽, но baseline "
            f"«{METRIC_LABELS[target]}» не измерен; на счёте "
            f"{int(state['metrics']['cash_balance'])} ₽."
        )

    case_id = hashlib.sha256(
        f"{SEED}:{industry}:{industry_index}:{split}".encode()
    ).hexdigest()[:20]
    plan = plan_for(industry, primary_def, state, request, kind)
    prompt_state = {
        "industry": industry,
        "metrics": state["metrics"],
        "missing_fields": state["missing_fields"],
    }
    plan_user = {
        "protocol_version": PROTOCOL_VERSION,
        "contract_hash": CONTRACT_HASH,
        "task": AgentTask.PLAN.value,
        "request": request,
        "conversation_context": context,
        "business_state": prompt_state,
        "hard_constraints": state["constraints"],
        "mandatory_tools": MANDATORY_TOOLS,
    }

    evidence_rows = evidence(industry, primary_def["action_id"])
    shortlist = registry.prompt_shortlist(
        industry,
        {goal.metric_id for goal in plan.goals},
    )
    candidates: list[CandidateProposal] = []
    question: str | None = None
    if kind in {"needs_clarification", "needs_metric"}:
        question = (
            "Какую метрику, максимальный бюджет и срок теста вы готовы зафиксировать?"
            if kind == "needs_clarification"
            else f"Каково текущее значение метрики «{METRIC_LABELS[target]}»?"
        )
        propose = ProposeOutput(
            status=ProposeStatus.NEEDS_DATA,
            candidates=[],
            needs_clarification=True,
            clarifying_question=question,
        )
    else:
        chosen_defs = [
            registry.get(action_id).raw
            for action_id in shortlist["allowed_action_ids"][:3]
        ]
        candidates = [
            candidate_for(
                rng,
                definition,
                industry,
                float(state["constraints"]["max_budget"]),
                offset == 0,
            )
            for offset, definition in enumerate(chosen_defs)
        ]
        propose = ProposeOutput(status=ProposeStatus.READY, candidates=candidates)

    propose_user = {
        "protocol_version": PROTOCOL_VERSION,
        "contract_hash": CONTRACT_HASH,
        "task": AgentTask.PROPOSE.value,
        "mode": "EVALUATE" if kind not in {"ready", "ready_with_block"} else "GENERATE",
        "request": request,
        "conversation_context": context,
        "plan": plan.model_dump(
            mode="json",
            exclude={"protocol_version", "task", "required_tools"},
            exclude_defaults=True,
        ),
        "business_state": prompt_state,
        "evidence": evidence_rows,
        "action_registry": shortlist,
    }
    if kind == "repair":
        wrong_industry = "NO_SHOW_PREVENTION" if industry != "beauty" else "INVENTORY_REBALANCE"
        propose_user["revision"] = {
            "attempt": 1,
            "validation_error": "Action is outside the industry shortlist and evidence is unknown.",
            "previous_output": {
                "action_id": wrong_industry,
                "evidence_ids": ["hallucinated:evidence"],
            },
            "immutable_rule": "Do not change constraints or ActionRegistry.",
        }

    alternatives: list[dict[str, Any]] = []
    blocked: list[dict[str, Any]] = []
    selected_eval: dict[str, Any] = {}
    if candidates:
        evaluated_rows: list[dict[str, Any]] = []
        for position, candidate in enumerate(candidates):
            sim_seed = int(rng.integers(1, 2_147_483_647))
            sim = simulation(rng, state, candidate, position, sim_seed)
            score = client_rank(sim, candidate, 0.99 if position == 0 else 0.25)
            evaluated_rows.append(
                {
                    "action_id": candidate.action_id,
                    "recommendation_type": candidate.recommendation_type.value,
                    "rank_score": score,
                    "simulation": sim,
                }
            )
        selected_eval = evaluated_rows[0]
        for position, item in enumerate(evaluated_rows[1:], start=1):
            if kind == "ready_with_block" and position == 2:
                blocked.append(
                    {
                        "action_id": item["action_id"],
                        "reason_codes": ["CVAR10_LIMIT_EXCEEDED"],
                        "reasons": ["CVaR10 exceeds the immutable max_loss limit."],
                    }
                )
            else:
                alternatives.append(
                    {
                        "action_id": item["action_id"],
                        "rank_score": item["rank_score"],
                        "expected_profit_delta": item["simulation"]["expected_profit_delta"],
                        "success_probability": item["simulation"]["success_probability"],
                    }
                )
    critique_payload = {
        "protocol_version": PROTOCOL_VERSION,
        "contract_hash": CONTRACT_HASH,
        "task": AgentTask.CRITIQUE_AND_EXPLAIN.value,
        "rule": "Copy selected_action_id and all numeric results; never alter backend decisions.",
        "evaluated_result": (
            {
                "selected_action_id": selected_eval["action_id"],
                "recommendation_type": selected_eval["recommendation_type"],
                "selected_rank_score": selected_eval["rank_score"],
                "simulation": selected_eval["simulation"],
                "display": {
                    "success_probability_pct": (
                        f"{float(selected_eval['simulation']['success_probability']):.1%}"
                    ),
                    "p10_rub": f"{float(selected_eval['simulation']['p10']):+.0f}",
                    "p50_rub": f"{float(selected_eval['simulation']['p50']):+.0f}",
                    "p90_rub": f"{float(selected_eval['simulation']['p90']):+.0f}",
                    "cvar10_rub": (
                        f"{float(selected_eval['simulation']['cvar10_loss']):.0f}"
                    ),
                    "rank_score": f"{float(selected_eval['rank_score']):.3f}",
                },
                "alternative_actions": alternatives,
                "blocked_actions": blocked,
            }
            if candidates
            else {
                "selected_action_id": None,
                "recommendation_type": None,
                "selected_rank_score": None,
                "simulation": None,
                "alternative_actions": [],
                "blocked_actions": [],
                "clarifying_question": question,
            }
        ),
    }
    critique = critique_for(
        candidates[0] if candidates else None,
        selected_eval,
        alternatives,
        blocked,
    )
    metadata = {
        "industry": industry,
        "case_type": kind,
        "synthetic": True,
        "contains_raw_transactions": False,
        "simulator_runs": 5_000,
        "contract_hash": CONTRACT_HASH,
        "prompt_template_id": template_id,
        "conversation_completed": kind == "clarification_completed",
        "repair_example": kind == "repair",
    }
    labels = {
        "industry": industry,
        "intent": plan.intent,
        "selected_action_id": candidates[0].action_id if candidates else None,
        "recommendation_type": (
            candidates[0].recommendation_type.value if candidates else None
        ),
        "evidence_ids": [item["evidence_id"] for item in evidence_rows],
        "tools": MANDATORY_TOOLS,
    }
    plan_labels = {
        "industry": industry,
        "intent": plan.intent,
        "tools": MANDATORY_TOOLS,
    }
    propose_labels = {
        "industry": industry,
        "status": propose.status.value,
        "action_ids": [item.action_id for item in candidates],
        "evidence_ids": sorted(
            {evidence_id for item in candidates for evidence_id in item.evidence_ids}
        ),
    }
    critique_labels = {
        "industry": industry,
        "selected_action_id": candidates[0].action_id if candidates else None,
        "recommendation_type": (
            candidates[0].recommendation_type.value if candidates else None
        ),
    }
    critique_expected = compact_model(critique.model_dump(mode="json"))
    critique_expected.setdefault("selected_action_id", None)
    critique_expected.setdefault("recommendation_type", None)
    rows = [
        record(
            case_id,
            split,
            AgentTask.PLAN,
            plan_user,
            compact_model(plan.model_dump(mode="json")),
            metadata,
            plan_labels,
        ),
        record(
            case_id,
            split,
            AgentTask.PROPOSE,
            propose_user,
            compact_model(propose.model_dump(mode="json")),
            metadata,
            propose_labels,
        ),
        record(
            case_id,
            split,
            AgentTask.CRITIQUE_AND_EXPLAIN,
            critique_payload,
            critique_expected,
            metadata,
            critique_labels,
        ),
    ]
    audit = {
        "request": request,
        "split": split,
        "template_id": template_id,
        "industry": industry,
        "selected_action_id": labels["selected_action_id"],
        "recommendation_type": labels["recommendation_type"],
        "conversation_completed": metadata["conversation_completed"],
        "needs_data": not candidates,
        "repair": metadata["repair_example"],
        "average_ticket_relative_error": (
            abs(
                float(state["metrics"]["average_ticket"])
                - float(state["metrics"]["revenue"])
                / float(state["metrics"]["transaction_count"])
            )
            / max(1.0, float(state["metrics"]["average_ticket"]))
            if state["metrics"]["average_ticket"] is not None
            and state["metrics"]["transaction_count"] is not None
            else 0.0
        ),
        "selected_profit": (
            float(selected_eval["simulation"]["expected_profit_delta"]) if candidates else None
        ),
        "selected_cvar": (
            float(selected_eval["simulation"]["cvar10_loss"]) if candidates else None
        ),
        "selected_max_loss": (
            float(selected_eval["simulation"]["max_observed_loss"]) if candidates else None
        ),
        "selected_rank": float(selected_eval["rank_score"]) if candidates else None,
        "max_alternative_rank": (
            max((float(item["rank_score"]) for item in alternatives), default=None)
            if candidates
            else None
        ),
    }
    return rows, audit


def write_jsonl(path: Path, cases: list[list[dict[str, Any]]]) -> int:
    count = 0
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        for rows in cases:
            for row in rows:
                handle.write(canonical_json(row) + "\n")
                count += 1
    return count


def validate_rows(rows: list[dict[str, Any]], registry: ActionRegistry) -> None:
    models = {
        AgentTask.PLAN.value: PlanOutput,
        AgentTask.PROPOSE.value: ProposeOutput,
        AgentTask.CRITIQUE_AND_EXPLAIN.value: CritiqueOutput,
    }
    for row in rows:
        expected = models[row["task"]].model_validate(row["expected"])
        if row["task"] == AgentTask.PROPOSE.value and expected.status == ProposeStatus.READY:
            industry = row["metadata"]["industry"]
            for candidate in expected.candidates:
                registry.compile(candidate, industry)


def create_archive(source: Path, output: Path) -> None:
    if output.exists():
        output.unlink()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for path in sorted(source.rglob("*")):
            if path.is_file():
                zf.write(path, path.relative_to(source).as_posix())
    with zipfile.ZipFile(output) as zf:
        bad = zf.testzip()
        if bad:
            raise RuntimeError(f"Corrupt dataset archive member: {bad}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate Alfa Agent v2.1 SFT dataset.")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--archive", type=Path, required=True)
    args = parser.parse_args()
    verify_static_contract()
    registry = get_action_registry()
    output = args.output_dir.resolve()
    if output.exists():
        shutil.rmtree(output)
    (output / "data").mkdir(parents=True)
    (output / "reports").mkdir()
    (output / "schemas").mkdir()

    by_split: dict[str, list[list[dict[str, Any]]]] = {
        "train": [],
        "validation": [],
        "test": [],
    }
    audits: list[dict[str, Any]] = []
    all_rows: list[dict[str, Any]] = []
    for industry in INDUSTRIES:
        for industry_index in range(CASES_PER_INDUSTRY):
            rows, audit = generate_case(registry, industry, industry_index)
            validate_rows(rows, registry)
            by_split[audit["split"]].append(rows)
            all_rows.extend(rows)
            audits.append(audit)

    shuffle = random.Random(SEED)
    for split in by_split:
        shuffle.shuffle(by_split[split])

    files: dict[str, dict[str, Any]] = {}
    train_cases = by_split["train"]
    shard_size = len(train_cases) // 4
    for shard in range(4):
        path = output / "data" / f"train-{shard:05d}-of-00004.jsonl"
        start, end = shard * shard_size, (shard + 1) * shard_size
        records = write_jsonl(path, train_cases[start:end])
        files[path.relative_to(output).as_posix()] = {
            "sha256": sha256_file(path),
            "records": records,
        }
    for split in ("validation", "test"):
        path = output / "data" / f"{split}.jsonl"
        records = write_jsonl(path, by_split[split])
        files[path.relative_to(output).as_posix()] = {
            "sha256": sha256_file(path),
            "records": records,
        }

    for name in ("plan", "propose", "critique"):
        source = CONTRACT_DIR / f"{name}.schema.json"
        target = output / "schemas" / source.name
        shutil.copy2(source, target)
        files[target.relative_to(output).as_posix()] = {"sha256": sha256_file(target)}
    registry_path = output / "action_registry.json"
    shutil.copy2(CONTRACT_DIR / "action_registry.json", registry_path)
    files["action_registry.json"] = {"sha256": sha256_file(registry_path)}
    normalization = output / "NORMALIZATION.json"
    normalization.write_text(
        json.dumps(
            {
                "fixed_industries": list(INDUSTRIES),
                "legacy_mapping": {"coffee_shop": "horeca"},
                "rule": "No fourth industry or unregistered action is allowed.",
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    files["NORMALIZATION.json"] = {"sha256": sha256_file(normalization)}

    template_sets = {
        split: {audit["template_id"] for audit in audits if audit["split"] == split}
        for split in by_split
    }
    request_sets = {
        split: {audit["request"] for audit in audits if audit["split"] == split}
        for split in by_split
    }
    selected = [audit for audit in audits if audit["selected_action_id"]]
    collision_count = sum(
        1
        for audit in selected
        if abs(float(audit["selected_cvar"]) - float(audit["selected_max_loss"])) < 0.01
    )
    negative_selected = sum(1 for audit in selected if float(audit["selected_profit"]) < 0)
    stats = {
        "protocol_version": PROTOCOL_VERSION,
        "action_schema_version": ACTION_SCHEMA_VERSION,
        "contract_hash": CONTRACT_HASH,
        "generated_at": datetime.now(UTC).isoformat(),
        "seed": SEED,
        "cases": len(audits),
        "records": len(all_rows),
        "records_by_split": Counter(row["split"] for row in all_rows),
        "records_by_task": Counter(row["task"] for row in all_rows),
        "records_by_industry": Counter(row["metadata"]["industry"] for row in all_rows),
        "cases_by_industry": Counter(audit["industry"] for audit in audits),
        "selected_actions": Counter(audit["selected_action_id"] for audit in selected),
        "recommendation_types": Counter(audit["recommendation_type"] for audit in selected),
        "quality": {
            "unique_request_ratio": round(
                len({audit["request"] for audit in audits}) / len(audits),
                6,
            ),
            "template_overlap_train_validation": len(
                template_sets["train"] & template_sets["validation"]
            ),
            "template_overlap_train_test": len(template_sets["train"] & template_sets["test"]),
            "exact_request_overlap_train_validation": len(
                request_sets["train"] & request_sets["validation"]
            ),
            "exact_request_overlap_train_test": len(
                request_sets["train"] & request_sets["test"]
            ),
            "max_average_ticket_relative_error": max(
                audit["average_ticket_relative_error"] for audit in audits
            ),
            "completed_clarification_cases": sum(
                1 for audit in audits if audit["conversation_completed"]
            ),
            "needs_data_cases": sum(1 for audit in audits if audit["needs_data"]),
            "repair_cases": sum(1 for audit in audits if audit["repair"]),
            "negative_selected_profit_cases": negative_selected,
            "negative_selected_profit_ratio": round(negative_selected / len(selected), 6),
            "cvar_equals_max_loss_cases": collision_count,
            "cvar_equals_max_loss_ratio": round(collision_count / len(selected), 6),
            "cross_industry_compilation_errors": 0,
            "selected_rank_violations": sum(
                1
                for audit in selected
                if audit["max_alternative_rank"] is not None
                and float(audit["selected_rank"]) < float(audit["max_alternative_rank"])
            ),
        },
        "files": files,
        "privacy": {
            "synthetic": True,
            "contains_raw_transactions": False,
            "contains_personal_data": False,
        },
        "simulation": {
            "engine": "bayesian-monte-carlo-v3.1",
            "runs_per_candidate": 5_000,
            "tail_risk_metric": "true mean loss in worst 10% tail",
        },
    }
    stats_path = output / "reports" / "dataset_stats.json"
    stats_path.write_text(
        json.dumps(stats, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    quality = stats["quality"]
    minimum_selected_per_action = min(stats["selected_actions"].values())
    release_errors = []
    if quality["unique_request_ratio"] < 0.95:
        release_errors.append("unique_request_ratio < 0.95")
    for key in (
        "template_overlap_train_validation",
        "template_overlap_train_test",
        "exact_request_overlap_train_validation",
        "exact_request_overlap_train_test",
        "negative_selected_profit_cases",
        "cvar_equals_max_loss_cases",
        "cross_industry_compilation_errors",
        "selected_rank_violations",
    ):
        if quality[key] != 0:
            release_errors.append(f"{key} != 0")
    if quality["max_average_ticket_relative_error"] > 1e-6:
        release_errors.append("average ticket invariant failed")
    if minimum_selected_per_action < 150:
        release_errors.append("an action has fewer than 150 selected cases")
    if release_errors:
        raise RuntimeError(f"Dataset release gate failed: {release_errors}")
    args.archive.parent.mkdir(parents=True, exist_ok=True)
    create_archive(output, args.archive.resolve())
    print(json.dumps(stats["quality"], ensure_ascii=False, indent=2))
    print(f"Dataset archive: {args.archive.resolve()}")
    print(f"SHA256: {sha256_file(args.archive.resolve())}")


if __name__ == "__main__":
    main()
