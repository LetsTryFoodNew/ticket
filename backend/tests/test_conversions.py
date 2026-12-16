"""Conversion attribution, required UTR, expired approval, and upload payloads."""

from __future__ import annotations

import hashlib
import json
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.models import ConversionEvent, Order, Ticket
from app.services import conversions
from app.timeutils import now_utc
from tests.test_flow import BUYER, admin_headers, make_order, next_utr, pending_order

CLICK = "GCL-CaseSensitive_123.abc"
FBCLID = "FBclickCaseSensitive_9"
UTMS = {
    "utm_source": "google",
    "utm_medium": "cpc",
    "utm_campaign": "concert launch",
    "utm_term": "Ajay Hooda",
    "utm_content": "ad variant B",
}
CONSENT_BODY = {
    "consent": True,
    "gclid": CLICK,
    "fbclid": FBCLID,
    "fbp": "fb.1.1700000000000.111222333",
    "fbc": "fb.1.1700000000123.FBclickCaseSensitive_9",
    **UTMS,
    "page_url": "https://ticket.arambh-group.com/?gclid=" + CLICK,
}


def approved(client: TestClient, order_id: str) -> dict:
    response = client.post(
        f"/api/admin/orders/{order_id}/approve",
        headers=admin_headers(client),
        json={"utr": next_utr()},
    )
    assert response.status_code == 200, response.text
    return response.json()


def enable_meta(monkeypatch: pytest.MonkeyPatch, *, test_code: str = "TEST123") -> None:
    monkeypatch.setattr(settings, "conversion_sending_enabled", True, raising=False)
    monkeypatch.setattr(settings, "meta_pixel_id", "1234567890", raising=False)
    monkeypatch.setattr(settings, "meta_capi_token", "test-capi-token", raising=False)
    monkeypatch.setattr(settings, "meta_test_event_code", test_code, raising=False)


def enable_google(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "conversion_sending_enabled", True, raising=False)
    monkeypatch.setattr(settings, "google_ads_customer_id", "123-456-7890", raising=False)
    monkeypatch.setattr(settings, "google_ads_conversion_action_id", "987654321", raising=False)
    monkeypatch.setattr(settings, "google_ads_login_customer_id", "1112223334", raising=False)
    monkeypatch.setattr(settings, "google_datamanager_access_token", "test-google-token", raising=False)
    monkeypatch.setattr(settings, "google_datamanager_validate_only", True, raising=False)


def capture_http(monkeypatch: pytest.MonkeyPatch) -> list[dict]:
    calls: list[dict] = []

    def fake(url: str, payload: dict, headers: dict | None = None):
        calls.append({"url": url, "payload": payload, "headers": headers or {}})
        return 200, json.dumps({"ok": True, "requestId": "req-1"})

    monkeypatch.setattr(conversions, "_http_post_json", fake)
    return calls


def test_consent_click_ids_are_stored_unchanged(client: TestClient, db: Session) -> None:
    order_id = make_order(client, quantity=2, **CONSENT_BODY)["order_id"]
    db.expire_all()
    order = db.get(Order, order_id)
    assert order is not None
    assert order.consent is True
    assert order.gclid == CLICK
    assert order.fbclid == FBCLID
    assert order.fbp == CONSENT_BODY["fbp"]
    assert order.fbc == CONSENT_BODY["fbc"]
    for key, value in UTMS.items():
        assert getattr(order, key) == value
    assert order.page_url == CONSENT_BODY["page_url"]
    assert order.user_agent == "testclient"
    assert order.client_ip


def test_fbc_is_built_from_fbclid_when_missing(client: TestClient, db: Session) -> None:
    body = {k: v for k, v in CONSENT_BODY.items() if k != "fbc"}
    order_id = make_order(client, quantity=1, **body)["order_id"]
    db.expire_all()
    order = db.get(Order, order_id)
    assert order is not None and order.fbc is not None
    parts = order.fbc.split(".")
    assert parts[:2] == ["fb", "1"] and parts[3] == FBCLID
    assert len(parts) == 4 and parts[2].isdigit()


def test_without_consent_nothing_ad_related_is_stored(client: TestClient, db: Session) -> None:
    order_id = make_order(client, quantity=1, **{**CONSENT_BODY, "consent": False})["order_id"]
    db.expire_all()
    order = db.get(Order, order_id)
    assert order is not None and order.consent is False
    assert order.gclid is None and order.fbclid is None and order.fbc is None
    assert order.fbp is None and order.page_url is None
    assert order.client_ip is None and order.user_agent is None
    assert order.utm_source is None


def test_approve_requires_unique_12_digit_utr_and_creates_no_duplicates(
    client: TestClient, db: Session
) -> None:
    order_id = pending_order(client, quantity=1)
    headers = admin_headers(client)
    assert client.post(f"/api/admin/orders/{order_id}/approve", headers=headers).status_code == 422
    assert client.post(
        f"/api/admin/orders/{order_id}/approve", headers=headers, json={"utr": "12345"}
    ).status_code == 422
    approved(client, order_id)
    assert db.query(Ticket).filter(Ticket.order_id == order_id).count() == 1


def test_expired_order_can_be_found_and_approved(client: TestClient, db: Session) -> None:
    order_id = pending_order(client, quantity=2)
    order = db.get(Order, order_id)
    assert order is not None
    order.expires_at = now_utc() - timedelta(minutes=5)
    order.status = "awaiting_payment"
    db.commit()

    # It still appears in the expired tab, and can be approved with a UTR.
    rows = client.get(
        "/api/admin/orders", params={"status": "expired"}, headers=admin_headers(client)
    ).json()
    assert [row["order_id"] for row in rows] == [order_id]
    approved(client, order_id)
    db.expire_all()
    order = db.get(Order, order_id)
    assert order is not None and order.status == "approved"
    assert db.query(Ticket).filter(Ticket.order_id == order_id).count() == 1


def test_expired_approval_respects_remaining_seats(
    client: TestClient, db: Session, tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.tiers import get_catalogue

    path = tmp_path / "tiers-small.json"
    path.write_text(json.dumps({"tiers": [{"code": "GENERAL", "name": "Entry", "price": 500, "seats": 3}]}))
    monkeypatch.setattr(settings, "tiers_file", str(path), raising=False)
    get_catalogue.cache_clear()

    expired_id = pending_order(client, quantity=3)
    order = db.get(Order, expired_id)
    assert order is not None
    order.status = "awaiting_payment"
    order.expires_at = now_utc() - timedelta(minutes=1)
    db.commit()
    # A new buyer takes one of the freed seats; only two remain, not three.
    new_id = make_order(client, quantity=1)["order_id"]
    assert new_id
    response = client.post(
        f"/api/admin/orders/{expired_id}/approve",
        headers=admin_headers(client),
        json={"utr": next_utr()},
    )
    assert response.status_code == 409
    assert "seat" in response.json()["detail"].lower()
    db.expire_all()
    assert db.get(Order, expired_id).status == "expired"
    assert db.query(Ticket).filter(Ticket.order_id == expired_id).count() == 0
    get_catalogue.cache_clear()


def test_conversions_queued_only_with_consent_and_once(client: TestClient, db: Session) -> None:
    without = pending_order(client, quantity=1)
    approved(client, without)
    assert db.query(ConversionEvent).filter(ConversionEvent.order_id == without).count() == 0

    with_consent = make_order(client, quantity=1, **CONSENT_BODY)["order_id"]
    client.post(f"/api/orders/{with_consent}/paid", json={"phone": BUYER["phone"]})
    approved(client, with_consent)
    events = db.query(ConversionEvent).filter(ConversionEvent.order_id == with_consent).all()
    assert sorted(e.platform for e in events) == ["google", "meta"]
    assert all(e.status == "queued" and e.attempts == 0 for e in events)
    # Sending is disabled by default: no network call and still queued.
    assert not settings.conversion_sending_enabled

    second = client.post(
        f"/api/admin/orders/{with_consent}/approve",
        headers=admin_headers(client),
        json={"utr": next_utr()},
    )
    assert second.status_code == 409
    db.expire_all()
    assert db.query(ConversionEvent).filter(ConversionEvent.order_id == with_consent).count() == 2


def test_meta_and_google_payloads_use_stored_ids_unchanged(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    enable_meta(monkeypatch, test_code="TEST42")
    enable_google(monkeypatch)
    calls = capture_http(monkeypatch)

    order_id = make_order(client, quantity=2, **CONSENT_BODY)["order_id"]
    client.post(f"/api/orders/{order_id}/paid", json={"phone": BUYER["phone"]})
    approved(client, order_id)

    assert len(calls) == 2
    meta_call = next(c for c in calls if "graph.facebook.com" in c["url"])
    google_call = next(c for c in calls if "datamanager.googleapis.com" in c["url"])

    assert "/v26.0/1234567890/events?" in meta_call["url"]
    meta = meta_call["payload"]
    assert meta["test_event_code"] == "TEST42"
    event = meta["data"][0]
    assert event["event_name"] == "Purchase" and event["event_id"] == order_id
    assert event["custom_data"] == {"value": 1000, "currency": "INR", "order_id": order_id}
    assert event["user_data"]["em"] == [
        hashlib.sha256(b"asha@example.com").hexdigest()
    ]
    assert event["user_data"]["ph"] == [
        hashlib.sha256(b"919876543210").hexdigest()
    ]
    assert event["user_data"]["fbc"] == CONSENT_BODY["fbc"]
    assert event["user_data"]["fbp"] == CONSENT_BODY["fbp"]

    assert google_call["url"].endswith("/v1/events:ingest")
    assert google_call["headers"]["Authorization"] == "Bearer test-google-token"
    g = google_call["payload"]
    assert g["validateOnly"] is True
    assert g["encoding"] == "HEX"
    assert g["destinations"][0]["operatingAccount"]["accountId"] == "1234567890"
    assert g["destinations"][0]["productDestinationId"] == "987654321"
    assert g["destinations"][0]["loginAccount"]["accountId"] == "1112223334"
    gevent = g["events"][0]
    assert gevent["adIdentifiers"] == {"gclid": CLICK}     # unchanged case
    assert gevent["transactionId"] == order_id
    assert gevent["conversionValue"] == 1000 and gevent["currency"] == "INR"
    assert gevent["eventTimestamp"].endswith("Z")
    assert gevent["userData"]["userIdentifiers"] == [
        {"emailAddress": hashlib.sha256(b"asha@example.com").hexdigest()},
        {"phoneNumber": hashlib.sha256(b"919876543210").hexdigest()},
    ]

    db.expire_all()
    rows = db.query(ConversionEvent).filter(ConversionEvent.order_id == order_id).all()
    assert {e.platform: e.status for e in rows} == {"meta": "sent", "google": "sent"}
    for row in rows:
        stored = json.loads(row.payload)
        sent = meta if row.platform == "meta" else g
        assert stored == sent
        assert row.attempts == 1 and row.sent_at is not None and row.response


def test_google_without_click_id_is_skipped_and_failure_retries(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    enable_meta(monkeypatch)
    enable_google(monkeypatch)
    calls: list[dict] = []
    fail = {"first": True}

    def fake(url: str, payload: dict, headers: dict | None = None):
        calls.append({"url": url, "payload": payload})
        if fail["first"]:
            raise conversions.ConversionSendError("HTTP 500: temporary")
        return 200, '{"events_received":1}'

    monkeypatch.setattr(conversions, "_http_post_json", fake)

    # No gclid: Google is skipped, Meta fails once and is retried.
    order_id = make_order(client, quantity=1, consent=True, fbclid=FBCLID)["order_id"]
    client.post(f"/api/orders/{order_id}/paid", json={"phone": BUYER["phone"]})
    approved(client, order_id)
    db.expire_all()
    rows = {
        e.platform: e
        for e in db.query(ConversionEvent).filter(ConversionEvent.order_id == order_id).all()
    }
    assert rows["google"].status == "skipped"
    assert rows["meta"].status == "failed" and rows["meta"].attempts == 1
    assert "temporary" in (rows["meta"].error or "")

    warnings = client.get("/api/admin/alerts", headers=admin_headers(client)).json()
    assert [w["order_id"] for w in warnings["failed_conversions"]] == [order_id]
    assert warnings["retryable_conversions"] == 1

    fail["first"] = False
    retry = client.post("/api/admin/conversions/retry", headers=admin_headers(client))
    assert retry.status_code == 200
    db.expire_all()
    rows = {
        e.platform: e
        for e in db.query(ConversionEvent).filter(ConversionEvent.order_id == order_id).all()
    }
    assert rows["meta"].status == "sent" and rows["meta"].attempts == 2
    assert client.get("/api/admin/alerts", headers=admin_headers(client)).json()["failed_conversions"] == []


def test_pending_over_24_hours_alert(client: TestClient, db: Session) -> None:
    order_id = pending_order(client, quantity=1)
    order = db.get(Order, order_id)
    assert order is not None
    order.utr_submitted_at = now_utc() - timedelta(hours=25)
    order.created_at = now_utc() - timedelta(hours=26)
    db.commit()
    alerts = client.get("/api/admin/alerts", headers=admin_headers(client)).json()
    stale = alerts["pending_over_24h"]
    assert len(stale) == 1
    assert stale[0]["order_id"] == order_id and stale[0]["waited_hours"] >= 24
