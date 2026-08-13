from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.agent.schemas import CandidateProposal, RecommendationType
from app.industry import normalize_business_kind
from app.schemas import CandidateParameters, CandidateSpec, SprintId

CONTRACT_DIR = Path(__file__).with_name("contracts")


class RegistryError(ValueError):
    pass


@dataclass(frozen=True)
class ActionDefinition:
    raw: dict[str, Any]

    @property
    def action_id(self) -> str:
        return str(self.raw["action_id"])

    @property
    def allowed_industries(self) -> set[str]:
        return set(self.raw["allowed_industries"])

    @property
    def recommendation_type(self) -> RecommendationType:
        return RecommendationType(self.raw["recommendation_type"])


class ActionRegistry:
    def __init__(self, payload: dict[str, Any]):
        if payload.get("schema_version") != "action-registry-v2.1":
            raise RegistryError("Unsupported ActionRegistry schema")
        industries = payload.get("supported_industries")
        if industries != ["horeca", "beauty", "ecommerce"]:
            raise RegistryError("ActionRegistry must contain exactly three fixed industries")
        actions = [ActionDefinition(item) for item in payload.get("actions", [])]
        if len(actions) != 9 or len({item.action_id for item in actions}) != 9:
            raise RegistryError("ActionRegistry v2.1 must contain nine unique actions")
        self.payload = payload
        self._actions = {item.action_id: item for item in actions}

    @property
    def schema_version(self) -> str:
        return str(self.payload["schema_version"])

    @property
    def action_ids(self) -> list[str]:
        return list(self._actions)

    def get(self, action_id: str) -> ActionDefinition:
        try:
            return self._actions[action_id]
        except KeyError as exc:
            raise RegistryError(f"Unknown action_id: {action_id}") from exc

    def allowed_for(self, business_kind: str) -> list[ActionDefinition]:
        industry = normalize_business_kind(business_kind)
        if industry not in {"horeca", "beauty", "ecommerce"}:
            raise RegistryError(f"Unsupported industry: {industry}")
        return [item for item in self._actions.values() if industry in item.allowed_industries]

    def prompt_shortlist(
        self,
        business_kind: str,
        goal_metrics: set[str] | None = None,
        max_actions: int = 3,
    ) -> dict[str, Any]:
        actions = self.allowed_for(business_kind)
        if goal_metrics:
            actions.sort(
                key=lambda item: (
                    item.raw["target_metric"] not in goal_metrics,
                    item.action_id,
                )
            )
        actions = actions[:max_actions]
        return {
            "schema_version": self.schema_version,
            "allowed_action_ids": [item.action_id for item in actions],
            "actions": [
                {
                    "action_id": item.action_id,
                    "recommendation_type": item.raw["recommendation_type"],
                    "allowed_parameters": item.raw["allowed_parameters"],
                    "default_parameters": item.raw["default_parameters"],
                    "default_budget": item.raw["default_budget"],
                    "default_duration_days": item.raw["default_duration_days"],
                    "title": item.raw["title_by_industry"][
                        normalize_business_kind(business_kind)
                    ],
                }
                for item in actions
            ],
        }

    def compile(self, proposal: CandidateProposal, business_kind: str) -> CandidateSpec:
        industry = normalize_business_kind(business_kind)
        definition = self.get(proposal.action_id)
        if industry not in definition.allowed_industries:
            raise RegistryError(f"{proposal.action_id} is not allowed for {industry}")
        if proposal.recommendation_type != definition.recommendation_type:
            raise RegistryError("LLM cannot change the registry recommendation type")

        raw_parameters = proposal.parameters.model_dump(exclude_none=True, exclude_defaults=True)
        allowed = definition.raw["allowed_parameters"]
        if not set(raw_parameters).issubset(allowed):
            forbidden = sorted(set(raw_parameters) - set(allowed))
            raise RegistryError(f"Forbidden parameters for {proposal.action_id}: {forbidden}")
        for name, value in raw_parameters.items():
            bounds = allowed[name]
            values = value if isinstance(value, list) else [value]
            for item in values:
                if item < bounds["minimum"] or item > bounds["maximum"]:
                    raise RegistryError(f"{name} is outside ActionRegistry bounds")

        title = definition.raw["title_by_industry"][industry]
        hypothesis = definition.raw["hypothesis_by_industry"][industry]
        return CandidateSpec(
            sprint_id=SprintId(proposal.action_id),
            title=proposal.title or title,
            hypothesis=proposal.hypothesis or hypothesis,
            parameters=CandidateParameters.model_validate(raw_parameters),
            budget=proposal.budget,
            duration_days=proposal.duration_days,
            target_metric=definition.raw["target_metric"],
            target_delta=float(definition.raw["target_delta"]),
            required_data=list(definition.raw["required_metrics"]),
            stop_conditions=list(definition.raw["stop_conditions"]),
            recommended_product_ids=list(definition.raw["eligible_product_ids"]),
            reversible=True,
        )

    def validate_spec(self, spec: CandidateSpec, business_kind: str) -> CandidateSpec:
        if spec.sprint_id in {SprintId.NO_ACTION, SprintId.REQUEST_DATA}:
            return spec
        industry = normalize_business_kind(business_kind)
        definition = self.get(spec.sprint_id.value)
        if industry not in definition.allowed_industries:
            raise RegistryError(f"{spec.sprint_id.value} is not allowed for {industry}")
        raw_parameters = spec.parameters.model_dump(exclude_none=True, exclude_defaults=True)
        allowed = definition.raw["allowed_parameters"]
        if not set(raw_parameters).issubset(allowed):
            raise RegistryError("Fallback contains parameters outside ActionRegistry")
        for name, value in raw_parameters.items():
            bounds = allowed[name]
            for item in value if isinstance(value, list) else [value]:
                if item < bounds["minimum"] or item > bounds["maximum"]:
                    raise RegistryError(f"{name} is outside ActionRegistry bounds")
        return spec


@lru_cache(maxsize=1)
def get_action_registry() -> ActionRegistry:
    path = CONTRACT_DIR / "action_registry.json"
    return ActionRegistry(json.loads(path.read_text(encoding="utf-8")))
