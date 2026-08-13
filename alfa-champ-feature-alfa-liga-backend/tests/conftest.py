from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


@pytest.fixture(scope="session")
def settings(tmp_path_factory: pytest.TempPathFactory) -> Settings:
    db_path = tmp_path_factory.mktemp("alfa_liga") / "test.db"
    return Settings(
        app_env="test",
        log_level="ERROR",
        database_url=f"sqlite:///{db_path}",
        cors_origins=["http://localhost:5173"],
        monte_carlo_runs=5_000,
    )


@pytest.fixture(scope="session")
def app(settings: Settings):
    return create_app(settings)


@pytest.fixture(scope="session")
def client(app) -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def generate_payload() -> dict[str, object]:
    return {
        "business_id": "coffee_demo",
        "mode": "GENERATE",
        "request": "Как увеличить повторные покупки и не уйти в минус?",
        "overrides": {
            "max_budget": 10_000,
            "max_loss": 5_000,
            "min_cash_reserve": 50_000,
        },
        "seed": 42,
    }


def evaluation_payload(
    text: str,
    *,
    business_id: str = "coffee_demo",
    seed: int = 42,
) -> dict[str, object]:
    return {
        "business_id": business_id,
        "mode": "EVALUATE",
        "request": text,
        "overrides": {
            "max_budget": 10_000,
            "max_loss": 5_000,
            "min_cash_reserve": 50_000,
        },
        "seed": seed,
    }


def prepare_and_launch_experiment(
    client: TestClient,
    candidate_id: str,
) -> dict[str, object]:
    created = client.post(
        "/api/experiments",
        json={"candidate_id": candidate_id, "confirmed": True},
    )
    assert created.status_code == 201
    experiment = created.json()
    assert experiment["status"] == "DRAFT"
    for task in experiment["execution_plan"]:
        if not task["required"]:
            continue
        response = client.patch(
            f"/api/experiments/{experiment['experiment_id']}/tasks/{task['task_id']}",
            json={"completed": True},
        )
        assert response.status_code == 200
        experiment = response.json()
    assert experiment["status"] == "READY"
    launched = client.post(f"/api/experiments/{experiment['experiment_id']}/launch")
    assert launched.status_code == 200
    assert launched.json()["status"] == "RUNNING"
    return launched.json()
