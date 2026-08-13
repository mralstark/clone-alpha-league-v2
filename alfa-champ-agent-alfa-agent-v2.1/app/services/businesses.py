from __future__ import annotations

import hashlib

from sqlalchemy.orm import Session

from app.fixtures import seed_synthetic_business
from app.models import Business
from app.schemas import BusinessRegistration, BusinessRegistrationResponse
from app.services.business_state import BusinessStateAdapter

NICHE_CONFIG: dict[str, dict[str, float | str]] = {
    "horeca": {
        "kind": "horeca",
        "transactions_per_day": 30,
        "average_ticket": 450.0,
        "variable_cost_min": 0.54,
        "variable_cost_max": 0.63,
        "morning_share": 0.12,
        "cash_balance": 250_000.0,
        "fixed_costs_60d": 240_000.0,
        "capacity_orders_per_hour": 18.0,
        "operating_hours_per_day": 12.0,
        "peer_repeat_rate": 0.34,
    },
    "ecommerce": {
        "kind": "ecommerce",
        "transactions_per_day": 18,
        "average_ticket": 3_500.0,
        "variable_cost_min": 0.62,
        "variable_cost_max": 0.72,
        "morning_share": 0.10,
        "cash_balance": 600_000.0,
        "fixed_costs_60d": 400_000.0,
        "capacity_orders_per_hour": 200.0,
        "operating_hours_per_day": 24.0,
        "peer_repeat_rate": 0.28,
    },
    "beauty": {
        "kind": "beauty",
        "transactions_per_day": 12,
        "average_ticket": 2_200.0,
        "variable_cost_min": 0.25,
        "variable_cost_max": 0.35,
        "morning_share": 0.16,
        "cash_balance": 350_000.0,
        "fixed_costs_60d": 350_000.0,
        "capacity_orders_per_hour": 4.0,
        "operating_hours_per_day": 10.0,
        "peer_repeat_rate": 0.42,
    },
}


class BusinessService:
    def __init__(self, state_adapter: BusinessStateAdapter):
        self.state_adapter = state_adapter

    def register(
        self, session: Session, payload: BusinessRegistration
    ) -> BusinessRegistrationResponse:
        inn_digest = hashlib.sha256(payload.inn.encode("utf-8")).hexdigest()
        business_id = f"biz_{inn_digest[:16]}"
        created = session.get(Business, business_id) is None
        if created:
            config = NICHE_CONFIG[payload.niche]
            phone_digits = "".join(character for character in payload.phone if character.isdigit())
            seed = int(inn_digest[:8], 16) % 2_147_483_647
            seed_synthetic_business(
                session,
                business_id=business_id,
                name=payload.company_name,
                seed=seed,
                include_cost=True,
                transactions_per_day=int(config["transactions_per_day"]),
                kind=str(config["kind"]),
                average_ticket=float(config["average_ticket"]),
                variable_cost_min=float(config["variable_cost_min"]),
                variable_cost_max=float(config["variable_cost_max"]),
                morning_share=float(config["morning_share"]),
                cash_balance=float(config["cash_balance"]),
                fixed_costs_60d=float(config["fixed_costs_60d"]),
                capacity_orders_per_hour=float(config["capacity_orders_per_hour"]),
                operating_hours_per_day=float(config["operating_hours_per_day"]),
                peer_repeat_rate=float(config["peer_repeat_rate"]),
                profile_extra={
                    "registration": {
                        "entity_type": payload.entity_type,
                        "niche": payload.niche,
                        "inn_hash": inn_digest,
                        "inn_last4": payload.inn[-4:],
                        "phone_last4": phone_digits[-4:],
                    }
                },
            )
            session.commit()

        state = self.state_adapter.build(session, business_id)
        return BusinessRegistrationResponse(
            business_id=business_id,
            created=created,
            business_state=state,
        )
