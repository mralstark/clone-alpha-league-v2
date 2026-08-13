from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from app.agent.schemas import CritiqueOutput, PlanOutput, ProposeOutput

PROTOCOL_VERSION = "alfa-agent-v2.1"
ACTION_SCHEMA_VERSION = "action-registry-v2.1"
CONTRACT_DIR = Path(__file__).with_name("contracts")


def canonical_json(value: Any) -> bytes:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def generated_schemas() -> dict[str, dict[str, Any]]:
    return {
        "plan": PlanOutput.model_json_schema(),
        "propose": ProposeOutput.model_json_schema(),
        "critique": CritiqueOutput.model_json_schema(),
    }


def load_static_contract() -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    registry = json.loads((CONTRACT_DIR / "action_registry.json").read_text(encoding="utf-8"))
    schemas = {
        name: json.loads((CONTRACT_DIR / f"{name}.schema.json").read_text(encoding="utf-8"))
        for name in ("plan", "propose", "critique")
    }
    return registry, schemas


def calculate_contract_hash(
    registry: dict[str, Any], schemas: dict[str, dict[str, Any]]
) -> str:
    bundle = {
        "protocol_version": PROTOCOL_VERSION,
        "action_schema_version": ACTION_SCHEMA_VERSION,
        "action_registry": registry,
        "schemas": schemas,
    }
    return hashlib.sha256(canonical_json(bundle)).hexdigest()


def verify_static_contract() -> str:
    registry, schemas = load_static_contract()
    if registry.get("schema_version") != ACTION_SCHEMA_VERSION:
        raise RuntimeError("ActionRegistry version drift")
    generated = generated_schemas()
    if canonical_json(generated) != canonical_json(schemas):
        raise RuntimeError("Pydantic agent schemas drifted from packaged JSON schemas")
    calculated = calculate_contract_hash(registry, schemas)
    manifest = json.loads((CONTRACT_DIR / "manifest.json").read_text(encoding="utf-8"))
    if manifest.get("contract_hash") != calculated:
        raise RuntimeError("Agent contract hash mismatch")
    return calculated


def _initial_hash() -> str:
    manifest = CONTRACT_DIR / "manifest.json"
    if not manifest.exists():
        return "UNGENERATED"
    return verify_static_contract()


CONTRACT_HASH = _initial_hash()
