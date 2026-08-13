from __future__ import annotations

from fastapi.testclient import TestClient


def test_registration_creates_persistent_business_without_exposing_pii(
    client: TestClient,
) -> None:
    payload = {
        "entity_type": "OOO",
        "inn": "7707083893",
        "company_name": "Тестовый интернет-магазин",
        "phone": "+7 (999) 123-45-67",
        "niche": "ecommerce",
    }
    created = client.post("/api/businesses", json=payload)
    assert created.status_code == 201
    body = created.json()
    assert body["business_id"].startswith("biz_")
    assert body["business_state"]["business_kind"] == "ecommerce"
    assert body["business_state"]["business_name"] == payload["company_name"]

    repeated = client.post("/api/businesses", json=payload)
    assert repeated.status_code == 201
    assert repeated.json()["business_id"] == body["business_id"]
    assert repeated.json()["created"] is False

    serialized = str(body)
    assert payload["inn"] not in serialized
    assert payload["phone"] not in serialized
