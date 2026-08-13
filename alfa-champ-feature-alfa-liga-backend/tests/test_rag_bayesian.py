from __future__ import annotations

from conftest import evaluation_payload, prepare_and_launch_experiment
from fastapi.testclient import TestClient


def test_rag_is_persisted_retrieved_and_attached_to_decision(client: TestClient) -> None:
    search = client.get(
        "/api/knowledge/search",
        params={"query": "Как повысить повторные покупки бонусом?", "business_id": "coffee_demo"},
    )
    assert search.status_code == 200
    items = search.json()["items"]
    assert items
    assert items[0]["document_id"] == "horeca-repeat-v1"
    assert items[0]["relevance_score"] > 0.2

    decision = client.post(
        "/api/decisions",
        json=evaluation_payload("Дать бонус 7% за повторный визит"),
    )
    assert decision.status_code == 201
    payload = decision.json()
    assert payload["decision_trace"]["retrieved_evidence"]
    assert payload["best_candidates"][0]["evidence"]
    assert payload["model_versions"]["retrieval"].startswith("stable-hash")


def test_recorded_outcome_changes_posterior_and_next_world_model(client: TestClient) -> None:
    before = client.get("/api/model/priors/REPEAT_BONUS").json()["effects"]
    primary_before = next(item for item in before if item["metric"] == "repeat_multiplier")

    decision = client.post(
        "/api/decisions",
        json=evaluation_payload("Дать бонус 7% за повторный визит", seed=99),
    ).json()
    candidate = decision["best_candidates"][0]
    simulation_before = candidate["simulation"]
    experiment = prepare_and_launch_experiment(client, candidate["candidate_id"])
    completed = client.patch(
        f"/api/experiments/{experiment['experiment_id']}/outcome",
        json={
            "actual_revenue_delta": 7_000,
            "actual_profit_delta": 2_500,
            "actual_target_delta": 0.22,
            "stopped_early": False,
        },
    )
    assert completed.status_code == 200
    update = completed.json()["bayesian_update"]
    assert update["metric"] == "repeat_multiplier"
    assert update["observation_count"] == primary_before["observation_count"] + 1
    assert update["posterior_mean"] != primary_before["posterior_mean"]

    next_decision = client.post(
        "/api/decisions",
        json=evaluation_payload("Дать бонус 7% за повторный визит", seed=99),
    ).json()
    primary_after = next(
        item
        for item in next_decision["best_candidates"][0]["bayesian_updates"]
        if item["metric"] == "repeat_multiplier"
    )
    assert primary_after["observation_count"] == update["observation_count"]
    assert primary_after["posterior_mean"] == update["posterior_mean"]
    assert next_decision["best_candidates"][0]["simulation"] != simulation_before


def test_hash_embeddings_are_reproducible_across_instances() -> None:
    from app.services.knowledge import StableHashEmbedder

    text = "Повторные покупки и бонус за следующий визит"
    assert StableHashEmbedder(256).encode(text) == StableHashEmbedder(256).encode(text)


def test_posteriors_are_isolated_by_business_kind(client: TestClient) -> None:
    coffee_before = client.get("/api/model/priors/REPEAT_BONUS").json()["effects"]
    coffee_primary = next(item for item in coffee_before if item["metric"] == "repeat_multiplier")

    registration = client.post(
        "/api/businesses",
        json={
            "entity_type": "OOO",
            "inn": "5001007322",
            "company_name": "Изолированный e-commerce",
            "phone": "+7 (999) 555-44-33",
            "niche": "ecommerce",
        },
    ).json()
    business_id = registration["business_id"]
    decision = client.post(
        "/api/decisions",
        json=evaluation_payload(
            "Дать бонус 7% за повторную покупку",
            business_id=business_id,
        ),
    ).json()
    candidate_id = decision["best_candidates"][0]["candidate_id"]
    experiment = prepare_and_launch_experiment(client, candidate_id)
    client.patch(
        f"/api/experiments/{experiment['experiment_id']}/outcome",
        json={
            "actual_revenue_delta": 20_000,
            "actual_profit_delta": 8_000,
            "actual_target_delta": 0.3,
            "stopped_early": False,
        },
    )

    coffee_after = client.get("/api/model/priors/REPEAT_BONUS").json()["effects"]
    coffee_primary_after = next(
        item for item in coffee_after if item["metric"] == "repeat_multiplier"
    )
    ecommerce_after = client.get(
        "/api/model/priors/REPEAT_BONUS",
        params={"business_id": business_id},
    ).json()
    ecommerce_primary = next(
        item for item in ecommerce_after["effects"] if item["metric"] == "repeat_multiplier"
    )
    assert coffee_primary_after["observation_count"] == coffee_primary["observation_count"]
    assert ecommerce_primary["observation_count"] >= 1
    assert ecommerce_primary["business_kind"] == "ecommerce"
