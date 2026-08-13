from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.catalog import ALFA_PRODUCT_CATALOG
from app.industry import normalize_business_kind
from app.models import (
    AlfaProduct,
    Business,
    BusinessEvent,
    KnowledgeItem,
    MetricSnapshot,
    ModelVersion,
)

INDUSTRY_METRIC_DEFAULTS: dict[str, list[tuple[str, float, str, float, bool]]] = {
    "horeca": [
        ("waste_rate", 0.052, "SYNTHETIC", 0.78, False),
    ],
    "ecommerce": [
        ("conversion_rate", 0.031, "SYNTHETIC", 0.80, False),
        ("cac", 720.0, "SYNTHETIC", 0.76, False),
        ("roas", 3.4, "SYNTHETIC", 0.76, False),
        ("return_rate", 0.074, "SYNTHETIC", 0.84, False),
        ("inventory_turnover", 4.8, "SYNTHETIC", 0.74, False),
    ],
    "beauty": [
        ("master_utilization", 0.68, "SYNTHETIC", 0.86, False),
        ("rebooking_rate", 0.41, "SYNTHETIC", 0.82, False),
        ("no_show_rate", 0.07, "SYNTHETIC", 0.88, False),
        ("cancellation_rate", 0.11, "SYNTHETIC", 0.82, False),
    ],
}


def _customer_hash(business_id: str, customer_number: int) -> str:
    return hashlib.sha256(f"{business_id}:{customer_number}".encode()).hexdigest()[:20]


def _seed_transactions(
    session: Session,
    business_id: str,
    *,
    seed: int,
    transactions_per_day: int,
    include_cost: bool,
    average_ticket: float = 365.0,
    variable_cost_min: float = 0.56,
    variable_cost_max: float = 0.62,
    morning_share: float = 0.11,
) -> None:
    rng = np.random.default_rng(seed)
    today = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    known_customers: list[str] = []
    next_customer = 1

    for day_offset in range(60, 0, -1):
        day = today - timedelta(days=day_offset)
        daily_count = max(12, int(rng.normal(transactions_per_day, 4)))
        for _ in range(daily_count):
            # The morning is deliberately weak: only around 11% of transactions.
            hour = (
                int(rng.integers(8, 11))
                if rng.random() < morning_share
                else int(rng.integers(11, 20))
            )

            if known_customers and rng.random() < 0.16:
                customer = known_customers[int(rng.integers(0, len(known_customers)))]
            else:
                customer = _customer_hash(business_id, next_customer)
                next_customer += 1
                known_customers.append(customer)

            ticket_std = max(50.0, average_ticket * 0.24)
            amount = round(
                float(
                    np.clip(
                        rng.normal(average_ticket, ticket_std),
                        average_ticket * 0.45,
                        average_ticket * 2.15,
                    )
                ),
                2,
            )
            payload: dict[str, object] = {
                "amount": amount,
                "hour": hour,
                "customer_hash": customer,
                "refunded": bool(rng.random() < 0.012),
                "payment_channel": "acquiring" if rng.random() < 0.91 else "cash",
            }
            if include_cost:
                payload["variable_cost"] = round(
                    amount * float(rng.uniform(variable_cost_min, variable_cost_max)), 2
                )

            session.add(
                BusinessEvent(
                    business_id=business_id,
                    event_type="TRANSACTION",
                    occurred_at=day.replace(
                        hour=hour,
                        minute=int(rng.integers(0, 60)),
                    ),
                    source="SYNTHETIC",
                    confidence=0.98,
                    is_missing=False,
                    payload=payload,
                )
            )


def seed_synthetic_business(
    session: Session,
    *,
    business_id: str,
    name: str,
    seed: int,
    include_cost: bool,
    transactions_per_day: int,
    kind: str = "coffee_shop",
    average_ticket: float = 365.0,
    variable_cost_min: float = 0.56,
    variable_cost_max: float = 0.62,
    morning_share: float = 0.11,
    cash_balance: float = 180_000.0,
    fixed_costs_60d: float = 180_000.0,
    capacity_orders_per_hour: float = 18.0,
    operating_hours_per_day: float = 12.0,
    peer_repeat_rate: float = 0.34,
    profile_extra: dict[str, object] | None = None,
) -> None:
    profile = {
        "cash_balance": cash_balance,
        "fixed_costs_60d": fixed_costs_60d,
        "capacity_orders_per_hour": capacity_orders_per_hour,
        "operating_hours_per_day": operating_hours_per_day,
        "cost_data_available": include_cost,
        "manual_constraints": {
            "max_budget": min(50_000.0, max(5_000.0, cash_balance * 0.06)),
            "max_loss": min(25_000.0, max(3_000.0, cash_balance * 0.03)),
            "min_cash_reserve": min(cash_balance * 0.6, max(30_000.0, cash_balance * 0.25)),
        },
        "known_missing_fields": ["marketing_attribution"],
        "fixture_note": "Synthetic baseline generated locally; not customer or bank data.",
    }
    profile.update(profile_extra or {})
    session.add(
        Business(
            id=business_id,
            name=name,
            kind=kind,
            profile=profile,
        )
    )
    _seed_transactions(
        session,
        business_id,
        seed=seed,
        transactions_per_day=transactions_per_day,
        include_cost=include_cost,
        average_ticket=average_ticket,
        variable_cost_min=variable_cost_min,
        variable_cost_max=variable_cost_max,
        morning_share=morning_share,
    )

    observed_at = datetime.now(UTC)
    snapshots = [
        ("cash_balance", cash_balance, "BANK", 0.99, False),
        ("peer_repeat_rate", peer_repeat_rate, "EXTERNAL", 0.82, False),
        ("peer_average_ticket", average_ticket * 1.07, "EXTERNAL", 0.82, False),
        ("marketing_attribution", None, "MANUAL", 0.0, True),
    ]
    snapshots.extend(INDUSTRY_METRIC_DEFAULTS[normalize_business_kind(kind)])
    for metric_name, value, source, confidence, is_missing in snapshots:
        session.add(
            MetricSnapshot(
                business_id=business_id,
                metric_name=metric_name,
                observed_at=observed_at,
                source=source,
                confidence=confidence,
                is_missing=is_missing,
                value={"value": value},
            )
        )


def seed_demo_data(session: Session) -> None:
    if session.get(Business, "coffee_demo") is not None:
        ensure_industry_metric_snapshots(session)
        session.commit()
        return

    seed_synthetic_business(
        session,
        business_id="coffee_demo",
        name="Кофейня на кампусе",
        seed=2026,
        include_cost=True,
        transactions_per_day=33,
    )
    seed_synthetic_business(
        session,
        business_id="coffee_missing_cost",
        name="Кофейня без данных о себестоимости",
        seed=2027,
        include_cost=False,
        transactions_per_day=25,
    )

    for product_id, item in ALFA_PRODUCT_CATALOG.items():
        session.add(
            AlfaProduct(
                id=product_id,
                name=item["name"],
                description=item["description"],
                integration_status="MOCK",
                actions=item["actions"],
                requires_confirmation=True,
                active=True,
            )
        )

    session.add(
        KnowledgeItem(
            id="coffee-peer-v1",
            kind="peer_benchmark",
            key="coffee_shop_small_city_v1",
            source="EXTERNAL",
            payload={
                "repeat_rate_median": 0.34,
                "average_ticket_median": 390.0,
                "method": "demonstration cohort assumption",
                "official_alfa_data": False,
            },
        )
    )

    model_rows = [
        (
            "base-qwen",
            "base_model",
            "Qwen/Qwen1.5-0.5B",
            {"runtime_loaded": False},
        ),
        (
            "lora-stage1",
            "policy_adapter",
            "lora-only-stage1",
            {"production_baseline": True, "adapter_present_in_repository": False},
        ),
        (
            "reft-stage1",
            "research_adapter",
            "joint-reft-stage1",
            {"production_baseline": False, "reason": "No statistically stable product gain"},
        ),
        (
            "simulator-v2",
            "simulator",
            "bayesian-monte-carlo-v2",
            {"runs": 5_000, "deterministic_seed": True, "posterior_aware": True},
        ),
        (
            "rag-v2",
            "retrieval",
            "stable-hash-words-and-trigrams-v1",
            {"database_backed": True, "evidence_in_decision": True},
        ),
        (
            "bayesian-v2",
            "feedback_model",
            "normal-inverse-gamma-v2",
            {"persistent_posterior": True, "updates_from_factual_outcomes": True},
        ),
    ]
    for row_id, model_type, version, metadata in model_rows:
        session.add(
            ModelVersion(
                id=row_id,
                model_type=model_type,
                version=version,
                metadata_json=metadata,
                active=True,
            )
        )

    session.commit()


def ensure_industry_metric_snapshots(session: Session) -> None:
    observed_at = datetime.now(UTC)
    businesses = list(session.scalars(select(Business)))
    existing = {
        (item.business_id, item.metric_name) for item in session.scalars(select(MetricSnapshot))
    }
    for business in businesses:
        kind = normalize_business_kind(business.kind)
        for metric_name, value, source, confidence, is_missing in INDUSTRY_METRIC_DEFAULTS[kind]:
            if (business.id, metric_name) in existing:
                continue
            session.add(
                MetricSnapshot(
                    business_id=business.id,
                    metric_name=metric_name,
                    observed_at=observed_at,
                    source=source,
                    confidence=confidence,
                    is_missing=is_missing,
                    value={"value": value},
                )
            )
