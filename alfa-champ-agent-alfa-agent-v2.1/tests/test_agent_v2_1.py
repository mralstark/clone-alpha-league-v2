from __future__ import annotations

import hashlib
import json
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.agent.contract import CONTRACT_HASH, PROTOCOL_VERSION, verify_static_contract
from app.agent.registry import RegistryError, get_action_registry
from app.agent.schemas import CandidateProposal, RecommendationType
from app.config import Settings
from app.industry import normalize_business_kind
from app.schemas import (
    BankEffect,
    CandidateParameters,
    CandidateSpec,
    SimulationResult,
    SprintId,
)
from app.services.ranking import CandidateRanker
from scripts.install_trained_adapter import install

EXPECTED_INDUSTRIES = ["horeca", "beauty", "ecommerce"]
EXPECTED_ACTIONS = {
    "MORNING_DISCOUNT",
    "REPEAT_BONUS",
    "MICRO_AD_TEST",
    "PRICE_CHANGE",
    "OPENING_HOURS_CHANGE",
    "PRODUCT_BUNDLE",
    "WASTE_REDUCTION",
    "INVENTORY_REBALANCE",
    "NO_SHOW_PREVENTION",
}


def _proposal(action_id: str, parameters: CandidateParameters) -> CandidateProposal:
    return CandidateProposal(
        action_id=action_id,
        recommendation_type=RecommendationType.GROWTH,
        parameters=parameters,
        budget=1_000,
        duration_days=7,
        title="Контролируемый тест",
        hypothesis="Проверяем клиентскую гипотезу на ограниченной группе.",
        rationale="Действие обратимо и укладывается в заданные ограничения.",
        evidence_ids=["evidence-1"],
    )


def test_contract_is_static_and_limited_to_three_industries() -> None:
    registry = get_action_registry()
    assert verify_static_contract() == CONTRACT_HASH
    assert registry.payload["supported_industries"] == EXPECTED_INDUSTRIES
    assert set(registry.action_ids) == EXPECTED_ACTIONS
    assert len(registry.action_ids) == 9


def test_registry_rejects_cross_industry_and_forbidden_parameters() -> None:
    registry = get_action_registry()
    inventory = _proposal(
        "INVENTORY_REBALANCE",
        CandidateParameters(inventory_discount_pct=10, stock_age_days=30),
    )
    with pytest.raises(RegistryError, match="not allowed for beauty"):
        registry.compile(inventory, "beauty")

    morning_with_bonus = _proposal(
        "MORNING_DISCOUNT",
        CandidateParameters(bonus_pct=5),
    )
    with pytest.raises(RegistryError, match="Forbidden parameters"):
        registry.compile(morning_with_bonus, "horeca")

    excessive_discount = _proposal(
        "MORNING_DISCOUNT",
        CandidateParameters(discount_pct=30),
    )
    with pytest.raises(RegistryError, match="outside ActionRegistry bounds"):
        registry.compile(excessive_discount, "horeca")


def test_agent_status_is_honest_before_weights_are_installed(client: TestClient) -> None:
    response = client.get("/api/agent/status")
    assert response.status_code == 200
    status = response.json()
    assert status["protocol_version"] == PROTOCOL_VERSION
    assert status["contract_hash"] == CONTRACT_HASH
    assert status["base_model"] == "Qwen/Qwen3-4B-Instruct-2507"
    assert status["base_model_revision"] == (
        "cdbee75f17c01a7cc42f958dc650907174af0554"
    )
    assert status["ready"] is False
    assert status["release_status"] == "NOT_INSTALLED"


def test_golden_path_covers_each_fixed_industry(client: TestClient) -> None:
    cases = [
        (
            "horeca",
            "coffee_demo",
            "Снизить списания продуктов на 10% на 7 дней",
            "WASTE_REDUCTION",
        )
    ]
    registrations = [
        (
            "beauty",
            "7736123456",
            "Студия красоты",
            "Снизить no-show: напоминание за 24 часа и предоплата 10%",
            "NO_SHOW_PREVENTION",
        ),
        (
            "ecommerce",
            "7810134567",
            "Интернет-магазин",
            "Перераспределить залежавшиеся остатки старше 30 дней со скидкой 10%",
            "INVENTORY_REBALANCE",
        ),
    ]
    for niche, inn, name, request, action_id in registrations:
        registration = client.post(
            "/api/businesses",
            json={
                "entity_type": "OOO",
                "inn": inn,
                "company_name": name,
                "phone": "+7 (999) 123-45-67",
                "niche": niche,
            },
        )
        assert registration.status_code == 201
        cases.append((niche, registration.json()["business_id"], request, action_id))

    for niche, business_id, request, expected_action in cases:
        response = client.post(
            "/api/decisions",
            json={
                "business_id": business_id,
                "mode": "EVALUATE",
                "request": request,
                "overrides": {
                    "max_budget": 10_000,
                    "max_loss": 5_000,
                    "min_cash_reserve": 30_000,
                },
                "seed": 42,
            },
        )
        assert response.status_code == 201
        payload = response.json()
        assert normalize_business_kind(payload["business_state"]["business_kind"]) == niche
        assert payload["best_candidates"][0]["sprint_id"] == expected_action
        assert payload["best_candidates"][0]["decision"] == "APPROVE"


def test_cvar_is_tail_mean_and_not_the_single_worst_draw(client: TestClient) -> None:
    response = client.post(
        "/api/decisions",
        json={
            "business_id": "coffee_demo",
            "mode": "EVALUATE",
            "request": "Дать скидку 9% утром",
            "overrides": {
                "max_budget": 10_000,
                "max_loss": 5_000,
                "min_cash_reserve": 50_000,
            },
            "seed": 42,
        },
    )
    assert response.status_code == 201
    card = response.json()["best_candidates"][0]
    simulation = card["simulation"]
    assert 0 < simulation["cvar10_loss"] < simulation["max_observed_loss"]
    assert simulation["worst_case_loss"] == simulation["max_observed_loss"]


def test_bank_economics_cannot_change_client_rank() -> None:
    settings = Settings(_env_file=None)
    ranker = CandidateRanker(settings)
    candidate = CandidateSpec(
        sprint_id=SprintId.REPEAT_BONUS,
        title="Бонус за повторную покупку",
        hypothesis="Повторные покупки вырастут без превышения риск-лимита.",
        parameters=CandidateParameters(bonus_pct=5),
        budget=1_000,
        duration_days=7,
        target_metric="repeat_rate",
        target_delta=0.02,
        required_data=["repeat_rate"],
        stop_conditions=["Остановить при убытке"],
        recommended_product_ids=[],
    )
    simulation = SimulationResult(
        success_probability=0.72,
        expected_revenue_delta=4_000,
        expected_profit_delta=1_500,
        p10=-300,
        p50=1_400,
        p90=3_200,
        cvar10_loss=450,
        max_observed_loss=900,
        worst_case_loss=900,
        cash_gap_probability=0.0,
        cash_reserve_breach_probability=0.02,
        capacity_overflow_probability=0.0,
        uncertainty_score=0.20,
        runs=5_000,
        seed=42,
        simulator_version="test",
    )

    def bank_effect(net: float) -> BankEffect:
        return BankEffect(
            incremental_payment_volume=net,
            incremental_transaction_count=100,
            estimated_fee_revenue=max(0, net),
            connected_product_count=1,
            estimated_service_cost=max(0, -net),
            net_bank_effect=net,
            assumptions=[],
        )

    assert ranker.score(candidate, simulation, bank_effect(-1_000_000)) == ranker.score(
        candidate,
        simulation,
        bank_effect(1_000_000),
    )


def _sha256(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _returned_adapter_zip(path: Path, release_status: str = "PASS") -> Path:
    adapter_config = b'{"peft_type":"LORA"}\n'
    adapter_weights = b"synthetic-test-weights"
    manifest = {
        "artifact_type": "peft_lora_adapter",
        "protocol_version": PROTOCOL_VERSION,
        "action_schema_version": "action-registry-v2.1",
        "contract_hash": CONTRACT_HASH,
        "base_model": "Qwen/Qwen3-4B-Instruct-2507",
        "base_model_revision": "cdbee75f17c01a7cc42f958dc650907174af0554",
        "release_status": release_status,
        "adapter_files": {
            "adapter_config.json": {
                "sha256": _sha256(adapter_config),
                "size": len(adapter_config),
            },
            "adapter_model.safetensors": {
                "sha256": _sha256(adapter_weights),
                "size": len(adapter_weights),
            },
        },
    }
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(
            "result/return_manifest.json",
            json.dumps(manifest, ensure_ascii=False),
        )
        archive.writestr("result/final_adapter/adapter_config.json", adapter_config)
        archive.writestr(
            "result/final_adapter/adapter_model.safetensors",
            adapter_weights,
        )
    return path


def test_adapter_import_accepts_only_exact_pass_contract(tmp_path: Path) -> None:
    project_root = tmp_path / "project"
    accepted = _returned_adapter_zip(tmp_path / "accepted.zip")
    runtime_manifest_path = install(accepted, project_root)
    runtime_manifest = json.loads(runtime_manifest_path.read_text(encoding="utf-8"))
    assert runtime_manifest["release_status"] == "PASS"
    assert runtime_manifest["contract_hash"] == CONTRACT_HASH
    assert (
        project_root
        / "artifacts/alfa_agent_v2_1/final_adapter/adapter_model.safetensors"
    ).is_file()

    rejected = _returned_adapter_zip(tmp_path / "rejected.zip", release_status="REJECT")
    with pytest.raises(RuntimeError, match="incompatible"):
        install(rejected, tmp_path / "rejected-project")
