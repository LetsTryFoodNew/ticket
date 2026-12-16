"""WhatsApp sending tests. No network: Meta is replaced by a fake transport."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.models import Email, Order, Ticket
from app.services import whatsapp
from tests.test_flow import admin_headers, next_utr, pending_order

MEDIA_ID = "1122334455"
MESSAGE_ID = "wamid.TEST"


@pytest.fixture
def whatsapp_on(monkeypatch: pytest.MonkeyPatch):
    """Turn WhatsApp on with fake credentials."""
    monkeypatch.setattr(settings, "whatsapp_phone_number_id", "999888777", raising=False)
    monkeypatch.setattr(settings, "whatsapp_access_token", "fake-token", raising=False)
    monkeypatch.setattr(settings, "whatsapp_template_name", "", raising=False)
    return settings


def fake_meta(
    monkeypatch: pytest.MonkeyPatch,
    *,
    fail_on: str | None = None,
    message_status: str = "accepted",
    blocked: bool = False,
) -> list[dict[str, Any]]:
    """Catch the calls that would have gone to Meta. Returns the call log."""
    calls: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            calls.append({"step": "health", "url": str(request.url), "body": None})
            entities = [{"entity_type": "PHONE_NUMBER", "can_send_message": "AVAILABLE"}]
            if blocked:
                entities.append(
                    {
                        "entity_type": "WABA",
                        "can_send_message": "BLOCKED",
                        "errors": [
                            {
                                "error_code": 141006,
                                "error_description": "There is an error with the payment method.",
                                "possible_solution": "Add a new payment method.",
                            }
                        ],
                    }
                )
            return httpx.Response(200, json={"health_status": {"entities": entities}})

        step = "media" if request.url.path.endswith("/media") else "messages"
        body: Any
        if step == "media":
            body = {"content_type": request.headers.get("content-type", ""), "size": len(request.content)}
        else:
            body = json.loads(request.content)
        calls.append(
            {
                "step": step,
                "url": str(request.url),
                "auth": request.headers.get("authorization"),
                "body": body,
            }
        )
        if fail_on == step:
            return httpx.Response(
                400,
                json={"error": {"message": "Recipient not in allowed list", "code": 131030}},
            )
        if step == "media":
            return httpx.Response(200, json={"id": MEDIA_ID})
        return httpx.Response(
            200, json={"messages": [{"id": MESSAGE_ID, "message_status": message_status}]}
        )

    real_client = httpx.Client

    def client_factory(*args: Any, **kwargs: Any) -> httpx.Client:
        kwargs["transport"] = httpx.MockTransport(handler)
        return real_client(*args, **kwargs)

    monkeypatch.setattr(whatsapp.httpx, "Client", client_factory)
    return calls


# --------------------------------------------------------------------------
# phone numbers
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "given",
    ["9876543210", "+919876543210", "919876543210", "98765 43210", "098765-43210"],
)
def test_phone_becomes_a_whatsapp_number(given: str) -> None:
    assert whatsapp.to_wa_number(given) == "919876543210"


# --------------------------------------------------------------------------
# the switch
# --------------------------------------------------------------------------


def test_switched_off_by_default(client: TestClient, db: Session) -> None:
    assert settings.whatsapp_enabled is False
    order_id = pending_order(client, quantity=1)
    client.post(f"/api/admin/orders/{order_id}/approve", headers=admin_headers(client), json={"utr": next_utr()})
    rows = db.execute(
        select(Email).where(Email.kind == whatsapp.KIND_WHATSAPP_TICKET)
    ).scalars().all()
    assert rows == []


def test_endpoint_says_so_when_switched_off(client: TestClient) -> None:
    order_id = pending_order(client, quantity=1)
    headers = admin_headers(client)
    client.post(f"/api/admin/orders/{order_id}/approve", headers=headers, json={"utr": next_utr()})

    response = client.post(f"/api/admin/orders/{order_id}/send-whatsapp", headers=headers)
    assert response.status_code == 503
    assert "WHATSAPP_PHONE_NUMBER_ID" in response.json()["detail"]

    config = client.get("/api/admin/config", headers=headers).json()
    assert config == {"whatsapp_enabled": False, "whatsapp_mode": "off"}


def test_config_reports_the_mode(client: TestClient, whatsapp_on, monkeypatch) -> None:
    headers = admin_headers(client)
    assert client.get("/api/admin/config", headers=headers).json()["whatsapp_mode"] == "free_form"
    monkeypatch.setattr(settings, "whatsapp_template_name", "ticket_ready", raising=False)
    assert client.get("/api/admin/config", headers=headers).json()["whatsapp_mode"] == "template"


# --------------------------------------------------------------------------
# sending
# --------------------------------------------------------------------------


def test_approve_sends_the_ticket_on_whatsapp(
    client: TestClient, db: Session, whatsapp_on, monkeypatch
) -> None:
    calls = fake_meta(monkeypatch)
    order_id = pending_order(client, quantity=2)
    response = client.post(
        f"/api/admin/orders/{order_id}/approve", headers=admin_headers(client), json={"utr": next_utr()}
    )
    assert response.status_code == 200, response.text

    assert [call["step"] for call in calls] == ["media", "messages"]
    upload, message = calls

    # the picture is uploaded, not linked, so the ticket needs no public URL
    assert "multipart/form-data" in upload["body"]["content_type"]
    assert upload["body"]["size"] > 1000
    assert upload["auth"] == "Bearer fake-token"
    assert "/v23.0/999888777/media" in upload["url"]

    ticket = db.execute(select(Ticket).where(Ticket.order_id == order_id)).scalar_one()
    body = message["body"]
    assert body["messaging_product"] == "whatsapp"
    assert body["to"] == "919876543210"
    assert body["type"] == "image"
    assert body["image"]["id"] == MEDIA_ID
    assert ticket.id in body["image"]["caption"]
    assert "only once" in body["image"]["caption"]

    row = db.execute(
        select(Email).where(Email.kind == whatsapp.KIND_WHATSAPP_TICKET)
    ).scalar_one()
    assert row.status == "sent"
    assert row.to_address == "919876543210"
    assert row.order_id == order_id
    assert row.error is None
    assert MESSAGE_ID in row.html_preview


def test_template_payload_has_the_image_header_and_six_values(
    client: TestClient, db: Session, whatsapp_on, monkeypatch
) -> None:
    monkeypatch.setattr(settings, "whatsapp_template_name", "ticket_ready", raising=False)
    monkeypatch.setattr(settings, "whatsapp_template_lang", "en_US", raising=False)
    calls = fake_meta(monkeypatch)

    order_id = pending_order(client, quantity=3)
    client.post(f"/api/admin/orders/{order_id}/approve", headers=admin_headers(client), json={"utr": next_utr()})

    template = calls[1]["body"]["template"]
    assert template["name"] == "ticket_ready"
    assert template["language"] == {"code": "en_US"}

    header, body = template["components"]
    assert header["parameters"][0]["image"] == {"id": MEDIA_ID}

    ticket = db.execute(select(Ticket).where(Ticket.order_id == order_id)).scalar_one()
    values = [param["text"] for param in body["parameters"]]
    assert len(values) == 6
    assert values[2] == ticket.id
    assert values[3] == "3"
    assert values[5] == settings.event_venue


def test_a_failure_is_recorded_and_does_not_break_approval(
    client: TestClient, db: Session, whatsapp_on, monkeypatch
) -> None:
    fake_meta(monkeypatch, fail_on="messages")
    order_id = pending_order(client, quantity=1)

    response = client.post(
        f"/api/admin/orders/{order_id}/approve", headers=admin_headers(client), json={"utr": next_utr()}
    )
    # the buyer still has a ticket: WhatsApp is an extra, never a gate
    assert response.status_code == 200
    assert response.json()["status"] == "approved"
    assert db.execute(select(Ticket).where(Ticket.order_id == order_id)).scalar_one() is not None

    row = db.execute(
        select(Email).where(Email.kind == whatsapp.KIND_WHATSAPP_TICKET)
    ).scalar_one()
    assert row.status == "failed"
    assert "131030" in row.error and "allowed list" in row.error


def test_upload_failure_is_recorded(client: TestClient, db: Session, whatsapp_on, monkeypatch) -> None:
    calls = fake_meta(monkeypatch, fail_on="media")
    order_id = pending_order(client, quantity=1)
    client.post(f"/api/admin/orders/{order_id}/approve", headers=admin_headers(client), json={"utr": next_utr()})

    assert [call["step"] for call in calls] == ["media"]  # no message was attempted
    row = db.execute(
        select(Email).where(Email.kind == whatsapp.KIND_WHATSAPP_TICKET)
    ).scalar_one()
    assert row.status == "failed"
    assert "Image upload failed" in row.error


def test_resend_endpoint_sends_again(client: TestClient, db: Session, whatsapp_on, monkeypatch) -> None:
    calls = fake_meta(monkeypatch)
    order_id = pending_order(client, quantity=1)
    headers = admin_headers(client)
    client.post(f"/api/admin/orders/{order_id}/approve", headers=headers, json={"utr": next_utr()})
    assert len(calls) == 2

    response = client.post(f"/api/admin/orders/{order_id}/send-whatsapp", headers=headers)
    assert response.status_code == 200
    assert "+919876543210" in response.json()["detail"]
    assert len(calls) == 4

    rows = db.execute(
        select(Email).where(Email.kind == whatsapp.KIND_WHATSAPP_TICKET)
    ).scalars().all()
    assert [row.status for row in rows] == ["sent", "sent"]


def test_resend_needs_a_real_order_with_a_ticket(client: TestClient, whatsapp_on, monkeypatch) -> None:
    fake_meta(monkeypatch)
    headers = admin_headers(client)

    missing = client.post("/api/admin/orders/TKT-NOPE-NOPE/send-whatsapp", headers=headers)
    assert missing.status_code == 404

    order_id = pending_order(client, quantity=1)  # pending, so no ticket yet
    not_yet = client.post(f"/api/admin/orders/{order_id}/send-whatsapp", headers=headers)
    assert not_yet.status_code == 409


def test_background_task_on_an_unknown_order_does_nothing(whatsapp_on, monkeypatch) -> None:
    calls = fake_meta(monkeypatch)
    whatsapp.send_ticket_whatsapp("TKT-GONE-GONE")  # must not raise
    assert calls == []


def test_send_ticket_returns_false_when_switched_off(client: TestClient, db: Session, monkeypatch) -> None:
    calls = fake_meta(monkeypatch)
    order_id = pending_order(client, quantity=1)
    client.post(f"/api/admin/orders/{order_id}/approve", headers=admin_headers(client), json={"utr": next_utr()})

    order = db.execute(select(Order).where(Order.id == order_id)).scalar_one()
    ticket = db.execute(select(Ticket).where(Ticket.order_id == order_id)).scalar_one()
    assert whatsapp.send_ticket(db, order, ticket) is False
    assert calls == []


# --------------------------------------------------------------------------
# Meta says 200 but will not deliver
# --------------------------------------------------------------------------


def test_a_held_message_is_not_called_sent(
    client: TestClient, db: Session, whatsapp_on, monkeypatch
) -> None:
    """Meta answers 200 for a message it quietly drops. The operator must know."""
    fake_meta(monkeypatch, message_status="held_for_quality_assessment")
    order_id = pending_order(client, quantity=1)
    client.post(f"/api/admin/orders/{order_id}/approve", headers=admin_headers(client), json={"utr": next_utr()})

    row = db.execute(
        select(Email).where(Email.kind == whatsapp.KIND_WHATSAPP_TICKET)
    ).scalar_one()
    assert row.status == "failed"
    assert "held_for_quality_assessment" in row.error
    assert "check_whatsapp" in row.error   # tells the operator what to run


def test_health_check_reads_meta_s_blockers(whatsapp_on, monkeypatch) -> None:
    fake_meta(monkeypatch, blocked=True)
    with httpx.Client() as client:
        healthy, problems = whatsapp.account_health(client)
    assert healthy is False
    assert len(problems) == 1
    assert "141006" in problems[0] and "WABA" in problems[0]
    assert "Add a new payment method." in problems[0]


def test_health_check_passes_a_clean_account(whatsapp_on, monkeypatch) -> None:
    fake_meta(monkeypatch, blocked=False)
    with httpx.Client() as client:
        healthy, problems = whatsapp.account_health(client)
    assert healthy is True and problems == []
