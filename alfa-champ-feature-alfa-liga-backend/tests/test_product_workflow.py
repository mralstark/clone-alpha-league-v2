from __future__ import annotations

from conftest import evaluation_payload, prepare_and_launch_experiment
from fastapi.testclient import TestClient


def _register(
    client: TestClient,
    *,
    inn: str,
    name: str,
    niche: str,
) -> str:
    response = client.post(
        "/api/businesses",
        json={
            "entity_type": "OOO",
            "inn": inn,
            "company_name": name,
            "phone": "+7 (999) 111-22-33",
            "niche": niche,
        },
    )
    assert response.status_code == 201
    return response.json()["business_id"]


def test_workspace_metrics_and_scenarios_are_industry_specific(client: TestClient) -> None:
    ecommerce_id = _register(
        client,
        inn="7810134567",
        name="Отраслевой магазин",
        niche="ecommerce",
    )
    beauty_id = _register(
        client,
        inn="7736123456",
        name="Отраслевая студия",
        niche="beauty",
    )
    horeca = client.get("/api/businesses/coffee_demo/workspace").json()
    ecommerce = client.get(f"/api/businesses/{ecommerce_id}/workspace").json()
    beauty = client.get(f"/api/businesses/{beauty_id}/workspace").json()

    assert {item["metric_id"] for item in horeca["metrics"]} >= {
        "morning_utilization",
        "waste_rate",
    }
    assert {item["metric_id"] for item in ecommerce["metrics"]} >= {
        "conversion_rate",
        "roas",
        "return_rate",
    }
    assert {item["metric_id"] for item in beauty["metrics"]} >= {
        "master_utilization",
        "rebooking_rate",
        "no_show_rate",
    }
    ecommerce_scenarios = {item["scenario_id"] for item in ecommerce["scenarios"]}
    assert "MORNING_DISCOUNT" not in ecommerce_scenarios
    assert "OPENING_HOURS_CHANGE" not in ecommerce_scenarios
    assert all(item["business_label"] for item in ecommerce["leaderboard"])


def test_decision_returns_one_actionable_recommendation_and_data_readiness(
    client: TestClient,
) -> None:
    readiness = client.get("/api/businesses/coffee_demo/readiness")
    assert readiness.status_code == 200
    assert readiness.json()["checks"]

    response = client.post(
        "/api/decisions",
        json=evaluation_payload("Дать бонус 7% за повторный визит на 10 дней"),
    )
    assert response.status_code == 201
    payload = response.json()
    recommendation = payload["recommendation"]
    assert recommendation["candidate_id"] == payload["best_candidates"][0]["candidate_id"]
    assert recommendation["headline"].startswith("Рекомендуем")
    assert len(recommendation["action_plan"]) == 7
    assert recommendation["protocol"]["test_group"]
    assert recommendation["protocol"]["control_group"]
    assert recommendation["protocol"]["success_criterion"]
    assert payload["readiness"]["status"] in {"READY", "LIMITED"}
    assert payload["readiness"]["checks"]


def test_experiment_requires_preparation_and_accepts_group_facts(client: TestClient) -> None:
    decision = client.post(
        "/api/decisions",
        json=evaluation_payload("Дать бонус 7% за повторный визит"),
    ).json()
    candidate_id = decision["recommendation"]["candidate_id"]
    draft = client.post(
        "/api/experiments",
        json={"candidate_id": candidate_id, "confirmed": True},
    ).json()
    assert draft["status"] == "DRAFT"
    premature = client.patch(
        f"/api/experiments/{draft['experiment_id']}/outcome",
        json={"actual_profit_delta": 1_000, "actual_revenue_delta": 2_000},
    )
    assert premature.status_code == 409

    running = prepare_and_launch_experiment(client, candidate_id)
    completed = client.patch(
        f"/api/experiments/{running['experiment_id']}/outcome",
        json={
            "baseline_metrics": {"revenue": 100_000, "profit": 20_000, "repeat_rate": 20},
            "test_metrics": {"revenue": 111_000, "profit": 24_500, "repeat_rate": 24},
            "control_metrics": {"revenue": 103_000, "profit": 20_500, "repeat_rate": 20.5},
            "additional_costs": 500,
            "external_events": "Без заметных внешних событий",
            "data_source": "MIXED",
            "stopped_early": False,
        },
    )
    assert completed.status_code == 200
    result = completed.json()
    assert result["actual_outcome"]["actual_profit_delta"] == 3_500
    assert result["actual_outcome"]["actual_target_delta"] > 0
    assert result["conclusion"]["verdict"] == "SCALE"
    assert result["conclusion"]["next_actions"]


def test_collaboration_story_can_be_found_viewed_and_answered(client: TestClient) -> None:
    stories = client.get(
        "/api/businesses/coffee_demo/stories",
        params={"story_type": "COLLABORATION", "q": "пекарня"},
    )
    assert stories.status_code == 200
    item = stories.json()["items"][0]
    assert item["story_type"] == "COLLABORATION"

    viewed = client.post(
        f"/api/stories/{item['story_id']}/views",
        params={"business_id": "coffee_demo"},
    )
    assert viewed.status_code == 200
    assert viewed.json()["viewed"] is True

    response = client.post(
        f"/api/stories/{item['story_id']}/responses",
        params={"business_id": "coffee_demo"},
        json={"message": "Готовы обсудить тест общего комбо на две недели."},
    )
    assert response.status_code == 201
    assert response.json()["status"] == "SENT"

    refreshed = client.get(
        "/api/businesses/coffee_demo/stories",
        params={"story_type": "COLLABORATION", "q": "пекарня"},
    ).json()["items"][0]
    assert refreshed["viewed"] is True
    assert refreshed["responded"] is True
