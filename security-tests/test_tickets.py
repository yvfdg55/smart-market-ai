"""Support tickets: customers see their own, staff see all, internal notes stay internal."""

from __future__ import annotations

import pyotp
from fastapi.testclient import TestClient

from testsupport import API, csrf, make_customer, register_and_login, set_role


def _make_support(app, email: str) -> tuple[TestClient, str]:
    client = TestClient(app)
    _, token = register_and_login(client, email, role="CUSTOMER")
    set_role(email, "SUPPORT")
    enroll = client.post(f"{API}/auth/mfa/enroll", headers=csrf(token)).json()
    activated = client.post(
        f"{API}/auth/mfa/activate",
        json={"code": pyotp.TOTP(enroll["secret"]).now()},
        headers=csrf(token),
    )
    assert activated.status_code == 200
    return client, token


def test_customer_creates_ticket_and_sees_only_their_own(app) -> None:
    customer, token = make_customer(app, "tk-cust@example.com")
    created = customer.post(
        f"{API}/support/tickets",
        json={"subject": "Order issue", "body": "My order has not arrived yet."},
        headers=csrf(token),
    )
    assert created.status_code == 201, created.text
    ticket_id = created.json()["id"]

    mine = customer.get(f"{API}/support/tickets").json()
    assert [t["id"] for t in mine] == [ticket_id]

    # Another customer cannot read, reply to, or observe the ticket at all.
    stranger, stranger_token = make_customer(app, "tk-stranger@example.com")
    assert stranger.get(f"{API}/support/tickets").json() == []
    assert stranger.get(f"{API}/support/tickets/{ticket_id}").status_code == 404
    assert (
        stranger.post(
            f"{API}/support/tickets/{ticket_id}/messages",
            json={"body": "Hello?"},
            headers=csrf(stranger_token),
        ).status_code
        == 404
    )
    assert (
        stranger.patch(
            f"{API}/support/tickets/{ticket_id}",
            json={"status": "closed"},
            headers=csrf(stranger_token),
        ).status_code
        == 403
    )

    # Anonymous callers are refused everywhere.
    anon = TestClient(app)
    assert anon.get(f"{API}/support/tickets").status_code == 401
    assert anon.post(f"{API}/support/tickets", json={"subject": "x", "body": "yyyy"}).status_code == 401


def test_support_sees_every_ticket_and_internal_notes_stay_internal(app) -> None:
    customer, token = make_customer(app, "tk-cust2@example.com")
    ticket_id = customer.post(
        f"{API}/support/tickets",
        json={"subject": "Refund question", "body": "I need a refund for item X."},
        headers=csrf(token),
    ).json()["id"]

    support, support_token = _make_support(app, "tk-support@example.com")
    all_tickets = support.get(f"{API}/support/tickets").json()
    assert ticket_id in [t["id"] for t in all_tickets]

    internal = support.post(
        f"{API}/support/tickets/{ticket_id}/messages",
        json={"body": "Checking the payment record.", "is_internal": True},
        headers=csrf(support_token),
    )
    assert internal.status_code == 201

    public_reply = support.post(
        f"{API}/support/tickets/{ticket_id}/messages",
        json={"body": "We are on it."},
        headers=csrf(support_token),
    )
    assert public_reply.status_code == 201

    # The customer sees the public reply but never the internal note.
    detail = customer.get(f"{API}/support/tickets/{ticket_id}").json()
    bodies = [m["body"] for m in detail["messages"]]
    assert "We are on it." in bodies
    assert "Checking the payment record." not in bodies
    assert all(not m["is_internal"] for m in detail["messages"])

    # The customer cannot post an internal note themselves.
    forged = customer.post(
        f"{API}/support/tickets/{ticket_id}/messages",
        json={"body": "secret note", "is_internal": True},
        headers=csrf(token),
    )
    assert forged.status_code == 403

    # Staff escalate and close the ticket.
    escalated = support.patch(
        f"{API}/support/tickets/{ticket_id}",
        json={"status": "escalated", "assign_to_me": True},
        headers=csrf(support_token),
    )
    assert escalated.status_code == 200
    assert escalated.json()["status"] == "escalated"
    assert escalated.json()["assigned_to"]
