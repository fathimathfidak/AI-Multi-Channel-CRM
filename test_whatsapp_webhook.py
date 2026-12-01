import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
import os
from threading import Lock

from fastapi.testclient import TestClient
import psycopg
import pytest

import backend.config as config
import backend.main as main
import backend.whatsapp_connections as whatsapp_connections
import backend.whatsapp_webhook as whatsapp_webhook


TEST_META_APP_SECRET = "whatsapp-webhook-test-secret"
TEST_WHATSAPP_APP_SECRET = "dedicated-whatsapp-app-secret"
_UNSET = object()
_TEST_OPT_OUT_MESSAGES = {
    "stop",
    "unsubscribe",
    "cancel",
    "end",
    "quit",
    "please stop",
    "please stop contacting me",
    "please stop sending these",
    "i want you to stop texting me",
    "do not message me again",
    "don't message me",
    "i don't want any more messages",
    "please unsubscribe me",
    "i want to opt out",
    "please remove me from your contact list",
    "take me off your mailing list",
    "never contact me again",
}


def _fake_opt_out_classification(message_type, message_text):
    if message_type != "text" or not isinstance(message_text, str):
        return False
    normalized = " ".join(message_text.casefold().split()).strip(
        " \t\r\n.!?,;:"
    )
    return normalized in _TEST_OPT_OUT_MESSAGES


@pytest.fixture(autouse=True)
def configure_meta_app_secret(monkeypatch):
    monkeypatch.setenv("META_APP_SECRET", TEST_META_APP_SECRET)
    monkeypatch.setenv("WHATSAPP_APP_SECRET", TEST_WHATSAPP_APP_SECRET)
    monkeypatch.setenv("WHATSAPP_GRAPH_API_VERSION", "v23.0")
    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", "")
    monkeypatch.setenv("WHATSAPP_BUSINESS_ACCOUNT_ID", "")
    monkeypatch.setenv("WHATSAPP_EMBEDDED_SIGNUP_ENABLED", "false")
    monkeypatch.setenv("WHATSAPP_INITIAL_AUTO_REPLY_ENABLED", "false")
    monkeypatch.setenv("WHATSAPP_CUSTOMER_FOLLOWUP_ENABLED", "false")


class FakeCursor:
    def __init__(self, leads=None, fail_message_insert=False):
        self.leads = leads or {}
        self.assignments = {}
        self.records = []
        self.result = None
        self.rows = []
        self.next_lead_id = 100
        self.next_assignment_id = 200
        self.fail_message_insert = fail_message_insert
        self.processed_message_ids = set()
        self.auto_reply_leads = set()
        self.followup_sequences = []
        self.followup_stages = []
        self.staff_revocation_exists = False
        self.rowcount = 1

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def execute(self, query, params=None):
        if (
            "whatsapp_consent_events AS revoked" in query
            and "SELECT EXISTS" in query
        ):
            self.records.append(("staff_revocation_check", {
                "query": query,
                "params": params or {},
            }))
            self.result = (self.staff_revocation_exists,)
        elif (
            "WHERE phone = %(phone)s" in query
            and "FROM public.leads" in query
        ):
            self.rows = []
            for key, value in self.leads.items():
                entries = value if isinstance(value, list) else [value]
                for entry in entries:
                    if isinstance(entry, tuple):
                        lead_id, display_phone, canonical_phone = entry
                    else:
                        lead_id = entry
                        display_phone = key
                        canonical_phone = key if key.startswith("+") else None
                    if (
                        display_phone == params["phone"]
                        or "".join(
                            character for character in display_phone
                            if character.isascii() and character.isdecimal()
                        ) == params["phone"]
                        or (
                            isinstance(canonical_phone, str)
                            and canonical_phone.startswith("+")
                            and canonical_phone[1:] == params["phone"]
                        )
                    ):
                        self.rows.append((lead_id,))
        elif (
            "SELECT lead_id, phone, canonical_phone" in query
            and "FROM public.leads" in query
        ):
            self.rows = []
            for key, value in self.leads.items():
                if isinstance(value, tuple):
                    self.rows.append(value)
                else:
                    canonical_phone = key if key.startswith("+") else f"+{key}"
                    self.rows.append(
                        (value, canonical_phone, canonical_phone)
                    )
        elif "is_whatsapp_opt_out_message" in query:
            is_opt_out = _fake_opt_out_classification(
                params["message_type"],
                params["message_text"],
            )
            self.records.append((
                "opt_out_classification",
                params | {"is_opt_out": is_opt_out},
            ))
            self.result = (is_opt_out,)
        elif "record_verified_whatsapp_inbound" in query:
            message_id = params["message_id"]
            if message_id in self.processed_message_ids:
                self.result = (False,)
            else:
                self.processed_message_ids.add(message_id)
                message_text = params["message_text"]
                self.records.append((
                    "processed_message",
                    params | {
                        "provider_message_id": message_id,
                        "message_content_sha256": (
                            hashlib.sha256(
                                message_text.encode("utf-8")
                            ).hexdigest()
                            if message_text is not None else None
                        ),
                        "ingested_at": datetime.now(timezone.utc),
                        "opt_out_detected": _fake_opt_out_classification(
                            params["message_type"],
                            message_text,
                        )
                    },
                ))
                self.result = (True,)
        elif (
            "SELECT sender_e164, provider_message_id, message_type" in query
            and "whatsapp_processed_messages" in query
        ):
            inbound = next(
                (
                    values for kind, values in self.records
                    if kind == "processed_message"
                    and values["message_id"] == params["message_id"]
                ),
                None,
            )
            self.result = (
                (
                    inbound["sender_e164"],
                    inbound["provider_message_id"],
                    inbound["message_type"],
                    inbound["message_content_sha256"],
                    inbound["provider_event_at"],
                )
                if inbound is not None else None
            )
        elif "INSERT INTO public.whatsapp_processed_messages" in query:
            message_id = params["message_id"]
            if message_id in self.processed_message_ids:
                self.result = None
            else:
                self.processed_message_ids.add(message_id)
                self.records.append(("processed_message", params))
                self.result = (message_id,)
        elif "link_verified_whatsapp_message" in query:
            self.records.append(("message_lead_link", params))
            self.result = (True,)
        elif "record_whatsapp_customer_stop" in query:
            self.records.append(("customer_stop", params))
            self.result = ("revoked",)
        elif "record_whatsapp_followup_not_interested" in query:
            self.records.append(("followup_not_interested", params))
            self.result = (True,)
        elif "clear_whatsapp_followup_suppression" in query:
            self.records.append(("followup_reengagement", params))
            self.result = (True,)
        elif (
            "whatsapp_consent_global_opt_outs" in query
            and "SELECT EXISTS" in query
        ):
            self.result = (
                any(kind == "customer_stop" for kind, _ in self.records),
            )
        elif "WITH cancelled_sequences AS" in query:
            provider_event_at = params["inbound_at"]
            cancelled_ids = {
                sequence["sequence_id"]
                for sequence in self.followup_sequences
                if sequence["lead_id"] == params["lead_id"]
                and sequence["status"] == "active"
                and (
                    provider_event_at is None
                    or sequence["started_at"] <= provider_event_at
                )
            }
            for sequence in self.followup_sequences:
                if sequence["sequence_id"] in cancelled_ids:
                    sequence["status"] = "cancelled"
            for stage in self.followup_stages:
                if (
                    stage["sequence_id"] in cancelled_ids
                    and stage["status"] in {"pending", "processing"}
                ):
                    stage["status"] = "cancelled"
                    stage["reason"] = params["reason"]
            if cancelled_ids:
                self.records.append((
                    "followups_cancelled",
                    params | {"sql": query},
                ))
            self.rows = [
                (stage.get("stage_id", 0),)
                for stage in self.followup_stages
                if stage["sequence_id"] in cancelled_ids
            ]
        elif "INSERT INTO public.whatsapp_common_auto_replies" in query:
            lead_id = params["lead_id"]
            if lead_id in self.auto_reply_leads:
                self.result = None
            else:
                self.auto_reply_leads.add(lead_id)
                self.records.append(("auto_reply_claim", params))
                self.result = (lead_id,)
        elif (
            "UPDATE public.whatsapp_common_auto_replies" in query
            and "send_started_at = clock_timestamp()" in query
        ):
            self.records.append(("send_started", params))
            self.result = (params["lead_id"],)
        elif "UPDATE public.whatsapp_common_auto_replies" in query:
            status = params.get("status")
            if status is None and "status = 'replied'" in query:
                status = "replied"
            if status is None and "status = 'unknown'" in query:
                status = "unknown"
            self.records.append((
                "auto_reply_status",
                {**params, "status": status},
            ))
            if "RETURNING lead_id" in query:
                self.result = (params["lead_id"],)
        elif (
            "SELECT received_at" in query
            and "whatsapp_processed_messages" in query
        ):
            inbound = next(
                (
                    values for kind, values in self.records
                    if kind == "processed_message"
                    and values["message_id"] == params["message_id"]
                ),
                None,
            )
            self.result = (
                (inbound["received_at"],) if inbound is not None else None
            )
        elif "SELECT campaign_id" in query:
            self.records.append((
                "campaign_lookup",
                params | {"sql": query},
            ))
            self.result = (77,)
        elif (
            "INSERT INTO public.whatsapp_customer_followup_sequences"
            in query
        ):
            self.records.append(("followup_sequence", params))
            self.result = (900,)
        elif (
            "INSERT INTO public.whatsapp_customer_followup_stages" in query
        ):
            self.records.append(("followup_stage", params | {"sql": query}))
        elif "regexp_replace(trim(phone)" in query:
            phone = params["phone"]
            self.result = (self.leads[phone],) if phone in self.leads else None
        elif "FROM public.market_sources" in query:
            self.result = (4,)
        elif "INSERT INTO public.leads" in query:
            lead_id = self.next_lead_id
            self.next_lead_id += 1
            self.records.append(("lead", params | {"lead_id": lead_id}))
            self.leads[params["phone"]] = lead_id
            self.result = (lead_id,)
        elif "UPDATE public.leads" in query:
            self.records.append(("lead_update", params | {"sql": query}))
        elif "SELECT user_id" in query and "FROM public.users" in query:
            self.rows = [(7,), (8,)]
        elif "SELECT la.user_id" in query:
            self.result = (self.assignments.get(params["lead_id"]),)
            if self.result[0] is None:
                self.result = None
        elif "nextval('public.lead_arrival_rotation_seq')" in query:
            self.result = (1,)
        elif "nextval('public.lead_assignments_id_seq')" in query:
            self.result = (self.next_assignment_id,)
            self.next_assignment_id += 1
        elif "INSERT INTO public.lead_assignments" in query:
            self.records.append(("assignment", params))
            self.assignments[params["lead_id"]] = params["user_id"]
        elif "INSERT INTO public.notification_table" in query:
            self.records.append(("notification", params))
        elif "INSERT INTO public.lead_messages" in query:
            if self.fail_message_insert:
                raise RuntimeError("message insert failed")
            self.records.append(("message", params))
            self.result = (1,)

    def fetchone(self):
        if self.result is not None:
            result, self.result = self.result, None
            return result
        if self.rows:
            return self.rows.pop(0)
        return None

    def fetchall(self):
        rows, self.rows = self.rows, []
        return rows


class FakeConnection:
    def __init__(self, cursor):
        self.cursor_instance = cursor
        self.commits = 0
        self.rollbacks = 0

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def cursor(self):
        return self.cursor_instance

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1


def payload(
    phone="919876543210",
    text="Hello CRM",
    timestamp=_UNSET,
    message_id="wamid.message-1",
    business_phone=None,
    phone_number_id=None,
    business_account_id=None,
):
    if timestamp is _UNSET:
        timestamp = str(int(datetime.now(timezone.utc).timestamp()))
    value = {
        "contacts": [{
            "profile": {"name": "Test Customer"},
            "wa_id": (
                phone[1:]
                if isinstance(phone, str) and phone.startswith("+")
                else phone
            ),
        }],
        "messages": [{
            "from": phone,
            "id": message_id,
            "timestamp": timestamp,
            "type": "text",
            "text": {"body": text},
        }],
    }
    if business_phone:
        value["metadata"] = {"display_phone_number": business_phone}
    if phone_number_id is None:
        phone_number_id = os.getenv("WHATSAPP_PHONE_NUMBER_ID") or None
    if phone_number_id:
        value.setdefault("metadata", {})["phone_number_id"] = phone_number_id
    return {
        "object": "whatsapp_business_account",
        "entry": [{
            **({"id": business_account_id} if business_account_id else {}),
            "changes": [{
                "field": "messages",
                "value": value,
            }],
        }],
    }


def signed_webhook_post(
    client,
    path="/webhooks/whatsapp",
    *,
    json_body=_UNSET,
    content=None,
    headers=None,
    signature_override=_UNSET,
    include_signature=True,
):
    request_headers = dict(headers or {})
    if json_body is not _UNSET:
        body = json.dumps(
            json_body,
            separators=(",", ":"),
        ).encode("utf-8")
        request_headers.setdefault("Content-Type", "application/json")
    elif content is not None:
        body = content.encode("utf-8") if isinstance(content, str) else content
    else:
        body = b""

    if include_signature:
        if signature_override is _UNSET:
            app_secret = (
                TEST_META_APP_SECRET
                if path == "/webhook"
                else TEST_WHATSAPP_APP_SECRET
            )
            signature = signature_for_body(body, app_secret)
        else:
            signature = signature_override
        if signature is not None:
            request_headers["X-Hub-Signature-256"] = signature

    return client.post(path, content=body, headers=request_headers)


def signature_for_body(body, secret=TEST_WHATSAPP_APP_SECRET):
    digest = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def install_connection(monkeypatch, cursor):
    connection = FakeConnection(cursor)
    monkeypatch.setattr(
        whatsapp_webhook, "_database_connection", lambda: connection)
    monkeypatch.setenv("WHATSAPP_ACCESS_TOKEN", "")
    return connection


def test_whatsapp_webhook_verification_prefers_specific_token(monkeypatch):
    monkeypatch.setenv("META_WEBHOOK_VERIFY_TOKEN", "shared-test-token")
    monkeypatch.setenv("WHATSAPP_WEBHOOK_VERIFY_TOKEN", "whatsapp-test-token")
    client = TestClient(main.app)
    response = client.get(
        "/webhooks/whatsapp",
        params={"hub.mode": "subscribe", "hub.verify_token": "whatsapp-test-token",
                "hub.challenge": "challenge-123"},
    )
    assert response.status_code == 200
    assert response.text == "challenge-123"
    shared_token_response = client.get(
        "/webhooks/whatsapp",
        params={"hub.mode": "subscribe", "hub.verify_token": "shared-test-token",
                "hub.challenge": "challenge-123"},
    )
    assert shared_token_response.status_code == 403


def test_whatsapp_webhook_verification_falls_back_to_shared_token(monkeypatch):
    monkeypatch.delenv("WHATSAPP_WEBHOOK_VERIFY_TOKEN", raising=False)
    monkeypatch.setenv("META_WEBHOOK_VERIFY_TOKEN", "shared-test-token")
    response = TestClient(main.app).get(
        "/webhooks/whatsapp",
        params={"hub.mode": "subscribe", "hub.verify_token": "shared-test-token",
                "hub.challenge": "challenge-123"},
    )
    assert response.status_code == 200
    assert response.text == "challenge-123"


@pytest.mark.parametrize(
    ("signature_override", "include_signature", "body"),
    [
        (None, False, b'{"entry":[]}'),
        ("sha256=not-a-digest", True, b'{"entry":[]}'),
        ("sha256=" + "0" * 64, True, b'{"entry":[]}'),
        ("sha256=" + "0" * 64, True, b'{"entry":'),
    ],
    ids=("missing", "malformed", "invalid", "invalid-before-json-parse"),
)
def test_invalid_webhook_signatures_are_rejected_before_processing(
    monkeypatch,
    signature_override,
    include_signature,
    body,
):
    cursor = FakeCursor()
    connection = install_connection(monkeypatch, cursor)

    response = signed_webhook_post(
        TestClient(main.app),
        content=body,
        signature_override=signature_override,
        include_signature=include_signature,
    )

    assert response.status_code == 401
    assert response.json() == {
        "detail": "Invalid WhatsApp webhook signature",
    }
    assert cursor.records == []
    assert connection.commits == 0


def test_tampered_webhook_body_is_rejected(monkeypatch):
    cursor = FakeCursor()
    connection = install_connection(monkeypatch, cursor)
    original_body = json.dumps(payload(), separators=(",", ":")).encode()
    tampered_body = original_body.replace(b"Hello CRM", b"Changed message")

    response = signed_webhook_post(
        TestClient(main.app),
        content=tampered_body,
        signature_override=signature_for_body(original_body),
    )

    assert response.status_code == 401
    assert cursor.records == []
    assert connection.commits == 0


def test_webhook_signature_requires_configured_app_secret(monkeypatch):
    monkeypatch.delenv("WHATSAPP_APP_SECRET")
    cursor = FakeCursor()
    connection = install_connection(monkeypatch, cursor)

    response = TestClient(main.app).post(
        "/webhooks/whatsapp",
        content=b"not parsed",
    )

    assert response.status_code == 503
    assert response.json() == {
        "detail": "WhatsApp webhook signature verification is not configured",
    }
    assert cursor.records == []
    assert connection.commits == 0


def test_dedicated_whatsapp_route_rejects_shared_app_signature(monkeypatch):
    cursor = FakeCursor()
    connection = install_connection(monkeypatch, cursor)
    body = json.dumps(payload(), separators=(",", ":")).encode("utf-8")

    response = signed_webhook_post(
        TestClient(main.app),
        content=body,
        signature_override=signature_for_body(body, TEST_META_APP_SECRET),
    )

    assert response.status_code == 401
    assert cursor.records == []
    assert connection.commits == 0


def test_new_number_creates_lead_assignment_notification_and_message(monkeypatch):
    cursor = FakeCursor()
    connection = install_connection(monkeypatch, cursor)
    response = signed_webhook_post(
        TestClient(main.app),
        json_body=payload(timestamp="1725559200"),
    )
    assert response.status_code == 200
    assert response.json()["stored_messages"] == 1
    assert [kind for kind, _ in cursor.records if kind in {
        "lead", "assignment", "notification", "message"
    }] == [
        "lead", "assignment", "notification", "message"]
    lead = next(params for kind, params in cursor.records if kind == "lead")
    message = next(params for kind,
                   params in cursor.records if kind == "message")
    assert lead["phone"] == "919876543210"
    assert lead["canonical_phone"] is None
    assert lead["name"] == "Test Customer"
    assert lead["source"] == "WhatsApp"
    assert lead["message"] == "Hello CRM"
    assert message["messages"] == "Hello CRM"
    assert message["message_lead_id"] == lead["lead_id"]
    assert message["message_sales_person_id"] == 7
    assert message["message_datetime"] == datetime(2024, 9, 5, 18, 0)
    assert connection.commits == 1
    assert connection.rollbacks == 0


def test_ctwa_referral_is_stored_with_message_and_connection(monkeypatch):
    cursor = FakeCursor(leads={"919876543210": 42})
    cursor.assignments[42] = 9
    install_connection(monkeypatch, cursor)
    monkeypatch.setattr(
        whatsapp_webhook,
        "whatsapp_embedded_signup_enabled",
        lambda: True,
    )
    monkeypatch.setattr(
        whatsapp_connections,
        "active_connection_index",
        lambda: {
            "222222222": {
                "connection_id": 73,
                "phone_number_id": "222222222",
                "whatsapp_business_account_id": "333333333",
                "connection_type": "coexistence",
            },
        },
    )
    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", "111111111")
    monkeypatch.setenv("WHATSAPP_BUSINESS_ACCOUNT_ID", "333333333")

    referral = {
        "source_type": "ad",
        "source_id": "23851234567890123",
        "source_url": "https://fb.me/example-ad",
        "headline": "Talk to our team",
        "body": "See how our service can help.",
        "media_type": "image",
        "image_url": "https://example.test/ad-image.jpg",
        "thumbnail_url": "https://example.test/ad-thumbnail.jpg",
        "ctwa_clid": "test-click-id",
        "future_meta_field": {"campaign": "launch"},
    }
    webhook_payload = payload(
        text="I saw your ad and would like to know more.",
        message_id="wamid.ctwa-1",
        phone_number_id="222222222",
        business_account_id="333333333",
    )
    webhook_payload["entry"][0]["changes"][0]["value"]["messages"][0][
        "referral"
    ] = referral

    event = whatsapp_webhook._message_events(webhook_payload)[0]
    processed, _reply_claim, message_stored = (
        whatsapp_webhook._process_event(cursor, event)
    )

    assert processed is True
    assert message_stored is True
    message = next(
        values for kind, values in cursor.records if kind == "message"
    )
    assert message["connection_id"] == 73
    assert message["message_lead_id"] == 42
    assert message["whatsapp_referral"].obj == referral


@pytest.mark.parametrize(
    ("phone_number_id", "business_account_id", "connection_id", "kind"),
    [
        ("1424986454036039", "3116664865190935", 1, "legacy"),
        ("1058623910662087", "1510962400399129", 2, "coexistence"),
    ],
)
def test_registered_number_routing_is_independent_of_sync_flag(
    monkeypatch,
    phone_number_id,
    business_account_id,
    connection_id,
    kind,
):
    monkeypatch.setenv("WHATSAPP_COEXISTENCE_SYNC_ENABLED", "false")
    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", "1424986454036039")
    monkeypatch.setenv("WHATSAPP_BUSINESS_ACCOUNT_ID", "3116664865190935")
    monkeypatch.setattr(
        whatsapp_webhook,
        "whatsapp_embedded_signup_enabled",
        lambda: True,
    )
    monkeypatch.setattr(
        whatsapp_connections,
        "active_connection_index",
        lambda: {
            "1424986454036039": {
                "connection_id": 1,
                "phone_number_id": "1424986454036039",
                "whatsapp_business_account_id": "3116664865190935",
                "connection_type": "legacy",
            },
            "1058623910662087": {
                "connection_id": 2,
                "phone_number_id": "1058623910662087",
                "whatsapp_business_account_id": "1510962400399129",
                "connection_type": "coexistence",
            },
        },
    )

    events = whatsapp_webhook._message_events(
        payload(
            phone_number_id=phone_number_id,
            business_account_id=business_account_id,
        )
    )

    assert len(events) == 1
    assert events[0]["phone_number_id"] == phone_number_id
    assert events[0]["connection_id"] == connection_id
    assert events[0]["connection_type"] == kind


def test_verified_stop_records_inbound_provenance_and_global_revocation(
    monkeypatch,
):
    cursor = FakeCursor()
    configure_auto_reply(monkeypatch, cursor)
    requests_sent = []
    monkeypatch.setattr(
        whatsapp_webhook.requests,
        "post",
        lambda *_args, **_kwargs: requests_sent.append(1),
    )

    response = signed_webhook_post(
        TestClient(main.app),
        json_body=payload(text="STOP", message_id="wamid.stop-1"),
    )

    assert response.status_code == 200
    processed = next(
        params
        for kind, params in cursor.records
        if kind == "processed_message"
    )
    assert processed["message_id"] == "wamid.stop-1"
    assert processed["sender_e164"] == "919876543210"
    assert processed["message_type"] == "text"
    assert processed["message_text"] == "STOP"
    assert any(kind == "customer_stop" for kind, _ in cursor.records)
    assert not any(kind == "auto_reply_claim" for kind, _ in cursor.records)
    assert requests_sent == []


@pytest.mark.parametrize(
    "text",
    [
        "UNSUBSCRIBE",
        "CANCEL",
        "Please stop contacting me",
        "Please STOP sending these",
        "I want you to stop texting me",
        "Do not message me again",
        "I don't want any more messages",
        "Please unsubscribe me",
        "I want to opt out",
        "Please remove me from your contact list",
    ],
)
def test_clear_opt_out_phrases_are_persisted_and_suppress_initial_reply(
    monkeypatch,
    text,
):
    cursor = FakeCursor(leads={"919876543210": 42})
    cursor.assignments[42] = 9
    configure_auto_reply(monkeypatch, cursor)
    monkeypatch.setenv("WHATSAPP_INITIAL_AUTO_REPLY_ENABLED", "true")
    requests_sent = []
    monkeypatch.setattr(
        whatsapp_webhook.requests,
        "post",
        lambda *_args, **_kwargs: requests_sent.append(1),
    )

    response = signed_webhook_post(
        TestClient(main.app),
        json_body=payload(text=text),
    )

    assert response.status_code == 200
    assert any(kind == "customer_stop" for kind, _ in cursor.records)
    assert not any(kind == "auto_reply_claim" for kind, _ in cursor.records)
    assert any(kind == "message" for kind, _ in cursor.records)
    assert requests_sent == []


@pytest.mark.parametrize(
    "text",
    [
        "Not Interested",
        "I'm not interested, thank you",
        "I am not interested in your offer",
        "No, not interested",
    ],
)
def test_explicit_not_interested_records_followup_suppression(
    monkeypatch,
    text,
):
    cursor = FakeCursor(leads={"919876543210": 42})
    cursor.assignments[42] = 9
    cursor.followup_sequences = [{
        "sequence_id": 1,
        "lead_id": 42,
        "started_at": datetime.now(timezone.utc) - timedelta(hours=1),
        "status": "active",
    }]
    cursor.followup_stages = [{
        "stage_id": 1,
        "sequence_id": 1,
        "status": "pending",
        "reason": None,
    }]
    install_connection(monkeypatch, cursor)

    response = signed_webhook_post(
        TestClient(main.app),
        json_body=payload(text=text, message_id="wamid.not-interested"),
    )

    assert response.status_code == 200
    suppression = next(
        values for kind, values in cursor.records
        if kind == "followup_not_interested"
    )
    assert suppression["message_text"] == text
    assert cursor.followup_sequences[0]["status"] == "cancelled"
    assert cursor.followup_stages[0]["reason"] == "customer_not_interested"


@pytest.mark.parametrize(
    "text",
    [
        "Hello",
        "I'm interested, but not interested in that option",
        "I was not interested before",
        "Please tell me what not interested means",
    ],
)
def test_ordinary_or_ambiguous_replies_do_not_suppress_future_followups(
    monkeypatch,
    text,
):
    cursor = FakeCursor(leads={"919876543210": 42})
    cursor.assignments[42] = 9
    install_connection(monkeypatch, cursor)

    response = signed_webhook_post(
        TestClient(main.app),
        json_body=payload(text=text),
    )

    assert response.status_code == 200
    assert not any(
        kind == "followup_not_interested"
        for kind, _ in cursor.records
    )


def test_explicit_reengagement_clears_followup_suppression(monkeypatch):
    cursor = FakeCursor(leads={"919876543210": 42})
    cursor.assignments[42] = 9
    install_connection(monkeypatch, cursor)

    response = signed_webhook_post(
        TestClient(main.app),
        json_body=payload(
            text="I'm interested",
            message_id="wamid.followup-reengagement",
        ),
    )

    assert response.status_code == 200
    assert any(
        kind == "followup_reengagement"
        for kind, _ in cursor.records
    )


@pytest.mark.parametrize(
    "text",
    [
        "Don't stop contacting me",
        "I don't want to stop messaging you",
        "I was told, please stop contacting me",
        "Can we cancel the meeting?",
        "Where is the unsubscribe setting?",
        "Tell me how opt out works",
    ],
)
def test_ambiguous_opt_out_wording_is_not_persisted_as_opt_out(
    monkeypatch,
    text,
):
    cursor = FakeCursor(leads={"919876543210": 42})
    cursor.assignments[42] = 9
    install_connection(monkeypatch, cursor)

    response = signed_webhook_post(
        TestClient(main.app),
        json_body=payload(text=text),
    )

    assert response.status_code == 200
    assert not any(kind == "customer_stop" for kind, _ in cursor.records)
    assert any(kind == "message" for kind, _ in cursor.records)


def test_duplicate_opt_out_delivery_is_processed_once(monkeypatch):
    cursor = FakeCursor(leads={"919876543210": 42})
    cursor.assignments[42] = 9
    install_connection(monkeypatch, cursor)
    client = TestClient(main.app)
    stop_event = payload(
        text="Please stop contacting me",
        message_id="wamid.stop-duplicate",
    )

    first = signed_webhook_post(client, json_body=stop_event)
    duplicate = signed_webhook_post(client, json_body=stop_event)

    assert first.status_code == duplicate.status_code == 200
    assert first.json()["stored_messages"] == 1
    assert duplicate.json()["stored_messages"] == 0
    assert sum(kind == "customer_stop" for kind, _ in cursor.records) == 1
    assert sum(kind == "message" for kind, _ in cursor.records) == 1


def test_existing_number_reuses_lead_without_second_assignment(monkeypatch):
    cursor = FakeCursor(leads={"+919876543210": 42})
    cursor.assignments[42] = 9
    configure_auto_reply(monkeypatch, cursor)
    requests_sent = []
    monkeypatch.setattr(
        whatsapp_webhook.requests,
        "post",
        lambda *_args, **_kwargs: requests_sent.append(1),
    )
    connection = install_connection(monkeypatch, cursor)
    response = signed_webhook_post(
        TestClient(main.app),
        json_body=payload(phone="+919876543210"),
    )
    assert response.status_code == 200
    assert [kind for kind, _ in cursor.records
            if kind in {"lead", "assignment", "notification", "message"}] == [
                "message"]
    inbound = next(
        values for kind, values in cursor.records if kind == "message"
    )
    assert inbound["message_lead_id"] == 42
    assert inbound["message_sales_person_id"] == 9
    assert requests_sent == []
    assert cursor.auto_reply_leads == set()
    lead_update = next(
        params for kind, params in cursor.records if kind == "lead_update"
    )
    assert lead_update["lead_id"] == 42
    assert lead_update["name"] == "Test Customer"
    assert lead_update["market_source_id"] == 4
    assert "source = 'WhatsApp'" in lead_update["sql"]
    assert connection.commits == 1


def test_documented_meta_callback_dispatches_whatsapp_to_crm(monkeypatch):
    cursor = FakeCursor()
    connection = install_connection(monkeypatch, cursor)

    response = signed_webhook_post(
        TestClient(main.app),
        path="/webhook",
        json_body=payload(),
    )

    assert response.status_code == 200
    assert response.json()["stored_messages"] == 1
    assert any(kind == "lead" for kind, _ in cursor.records)
    assert any(kind == "message" for kind, _ in cursor.records)
    assert connection.commits == 1


def test_legacy_webhook_rejects_dedicated_whatsapp_signature(monkeypatch):
    cursor = FakeCursor()
    connection = install_connection(monkeypatch, cursor)
    body = json.dumps(payload(), separators=(",", ":")).encode("utf-8")

    response = signed_webhook_post(
        TestClient(main.app),
        path="/webhook",
        content=body,
        signature_override=signature_for_body(
            body,
            TEST_WHATSAPP_APP_SECRET,
        ),
    )

    assert response.status_code == 401
    assert cursor.records == []
    assert connection.commits == 0


def test_documented_meta_callback_rejects_invalid_whatsapp_signature(
    monkeypatch,
):
    cursor = FakeCursor()
    connection = install_connection(monkeypatch, cursor)

    response = signed_webhook_post(
        TestClient(main.app),
        path="/webhook",
        json_body=payload(),
        signature_override="sha256=" + "0" * 64,
    )

    assert response.status_code == 401
    assert cursor.records == []
    assert connection.commits == 0


def test_shared_callback_checks_raw_signature_before_json_parsing(monkeypatch):
    cursor = FakeCursor()
    connection = install_connection(monkeypatch, cursor)
    body = (
        b'{ "object" : "whatsapp_business_account", '
        b'"entry": [invalid json'
    )

    response = signed_webhook_post(
        TestClient(main.app),
        path="/webhook",
        content=body,
        include_signature=False,
    )

    assert response.status_code == 401
    assert response.json() == {
        "detail": "Invalid WhatsApp webhook signature",
    }
    assert cursor.records == []
    assert connection.commits == 0


def test_shared_callback_verifies_exact_raw_whitespace_body(monkeypatch):
    cursor = FakeCursor()
    connection = install_connection(monkeypatch, cursor)
    body = json.dumps(
        {
            "object": "whatsapp_business_account",
            "entry": [{
                "changes": [{
                    "field": "statuses",
                    "value": {"statuses": []},
                }],
            }],
        },
        indent=2,
    ).encode()

    response = signed_webhook_post(
        TestClient(main.app),
        path="/webhook",
        content=body,
    )

    assert response.status_code == 200
    assert response.json()["stored_messages"] == 0
    assert cursor.records == []
    assert connection.commits == 0


@pytest.mark.parametrize(
    ("signature_override", "include_signature", "reason"),
    [
        (None, False, "missing"),
        ("sha256=not-a-digest", True, "malformed"),
        ("sha256=" + "0" * 64, True, "mismatch"),
    ],
)
def test_signature_rejection_logs_safe_reason_only(
    monkeypatch,
    caplog,
    signature_override,
    include_signature,
    reason,
):
    cursor = FakeCursor()
    install_connection(monkeypatch, cursor)
    customer_message = payload()
    body = json.dumps(customer_message, separators=(",", ":")).encode()

    response = signed_webhook_post(
        TestClient(main.app),
        path="/webhook",
        content=body,
        signature_override=signature_override,
        include_signature=include_signature,
    )

    assert response.status_code == 401
    assert f"reason={reason}" in caplog.text
    assert TEST_META_APP_SECRET not in caplog.text
    assert customer_message["entry"][0]["changes"][0]["value"]["messages"][0][
        "text"
    ]["body"] not in caplog.text


@pytest.mark.parametrize(
    ("configured_name", "configured_value", "event_kwargs"),
    [
        (
            "WHATSAPP_PHONE_NUMBER_ID",
            "connected-phone-id",
            {"phone_number_id": "different-phone-id"},
        ),
        (
            "WHATSAPP_BUSINESS_ACCOUNT_ID",
            "connected-business-id",
            {"business_account_id": "different-business-id"},
        ),
    ],
)
def test_events_for_unconfigured_whatsapp_identity_are_ignored(
    monkeypatch,
    configured_name,
    configured_value,
    event_kwargs,
):
    monkeypatch.setenv(configured_name, configured_value)
    cursor = FakeCursor()
    connection = install_connection(monkeypatch, cursor)

    response = signed_webhook_post(
        TestClient(main.app),
        json_body=payload(**event_kwargs),
    )

    assert response.status_code == 200
    assert response.json()["stored_messages"] == 0
    assert cursor.records == []
    assert connection.commits == 0


def test_different_country_code_does_not_match(monkeypatch):
    cursor = FakeCursor(leads={"+919876543210": 42})
    install_connection(monkeypatch, cursor)
    response = signed_webhook_post(
        TestClient(main.app),
        json_body=payload(phone="14155552671"),
    )
    assert response.status_code == 200
    assert [kind for kind, _ in cursor.records if kind in {
        "lead", "assignment", "notification", "message"
    }] == [
        "lead", "assignment", "notification", "message"]


@pytest.mark.parametrize(
    "phone",
    [None, ""],
)
def test_missing_sender_does_not_create_lead_or_message(monkeypatch, phone):
    cursor = FakeCursor()
    connection = install_connection(monkeypatch, cursor)
    monkeypatch.setattr(
        whatsapp_webhook,
        "whatsapp_initial_auto_reply_enabled",
        lambda: True,
    )
    response = signed_webhook_post(
        TestClient(main.app),
        json_body=payload(phone=phone),
    )
    assert response.status_code == 200
    assert response.json()["stored_messages"] == 0
    assert cursor.records == []
    assert cursor.auto_reply_leads == set()
    assert connection.commits == 1


def test_unique_legacy_phone_match_stores_message_without_creating_lead(
    monkeypatch,
):
    cursor = FakeCursor(
        leads={"legacy": (42, "919876543210", None)},
    )
    install_connection(monkeypatch, cursor)

    response = signed_webhook_post(
        TestClient(main.app),
        json_body=payload(phone="919876543210"),
    )

    assert response.status_code == 200
    assert response.json()["stored_messages"] == 1
    assert not any(kind in {"lead", "assignment"}
                   for kind, _ in cursor.records)
    assert sum(kind == "message" for kind, _ in cursor.records) == 1
    assert not any("whatsapp_customer_followup" in str(values)
                   for _, values in cursor.records)


def test_formatted_legacy_phone_reply_is_stored_on_matching_lead(monkeypatch):
    formatted_phone = "+1 (415) 555-2671"
    cursor = FakeCursor(
        leads={"legacy-formatted": (42, formatted_phone, None)},
    )
    install_connection(monkeypatch, cursor)

    response = signed_webhook_post(
        TestClient(main.app),
        json_body=payload(phone="14155552671"),
    )

    assert response.status_code == 200
    assert response.json()["stored_messages"] == 1
    assert not any(kind in {"lead", "assignment"} for kind, _ in cursor.records)
    inbound = next(
        params for kind, params in cursor.records if kind == "message"
    )
    assert inbound["message_lead_id"] == 42
    linked_message = next(
        params for kind, params in cursor.records
        if kind == "message_lead_link"
    )
    assert linked_message["lead_id"] == 42


@pytest.mark.parametrize(
    "raw_phone",
    ["12345", "971551373275", "919809577803"],
)
def test_raw_sender_matches_exact_lead_phone(monkeypatch, raw_phone):
    cursor = FakeCursor(leads={raw_phone: 42})
    install_connection(monkeypatch, cursor)

    response = signed_webhook_post(
        TestClient(main.app),
        json_body=payload(phone=raw_phone),
    )

    assert response.status_code == 200
    assert response.json()["stored_messages"] == 1
    assert response.json()["messages"][0]["sender"] == raw_phone
    assert not any(kind in {"lead", "assignment"}
                   for kind, _ in cursor.records)
    stored_message = next(
        params for kind, params in cursor.records if kind == "message"
    )
    assert stored_message["message_lead_id"] == 42


def test_duplicate_raw_sender_matches_remain_ambiguous(monkeypatch):
    raw_phone = "12345"
    cursor = FakeCursor(leads={
        raw_phone: [
            (42, raw_phone, None),
            (43, raw_phone, None),
        ],
    })
    install_connection(monkeypatch, cursor)

    response = signed_webhook_post(
        TestClient(main.app),
        json_body=payload(phone=raw_phone),
    )

    assert response.status_code == 200
    assert response.json()["stored_messages"] == 0
    assert not any(
        kind in {"lead", "assignment", "message"}
        for kind, _ in cursor.records
    )


def test_raw_sender_stop_is_recorded_without_phone_reformatting(monkeypatch):
    raw_phone = "12345"
    cursor = FakeCursor(leads={raw_phone: 42})
    cursor.assignments[42] = 9
    configure_auto_reply(monkeypatch, cursor)

    response = signed_webhook_post(
        TestClient(main.app),
        json_body=payload(phone=raw_phone, text="STOP"),
    )

    assert response.status_code == 200
    stored = next(
        values for kind, values in cursor.records
        if kind == "processed_message"
    )
    assert stored["sender_e164"] == raw_phone
    assert sum(kind == "customer_stop" for kind, _ in cursor.records) == 1
    assert not any(kind == "auto_reply_send_started" for kind,
                   _ in cursor.records)


def test_non_message_event_does_not_write(monkeypatch):
    cursor = FakeCursor()
    install_connection(monkeypatch, cursor)
    response = signed_webhook_post(
        TestClient(main.app),
        json_body={
            "entry": [{"changes": [{"field": "statuses", "value": {}}]}]},
    )
    assert response.status_code == 200
    assert cursor.records == []


def test_malformed_payload_behavior_is_unchanged():
    response = signed_webhook_post(
        TestClient(main.app),
        content='{"entry":',
        headers={"Content-Type": "application/json"},
    )
    assert response.status_code == 400
    assert response.json() == {
        "detail": "Invalid WhatsApp webhook JSON payload"}


def test_non_object_payload_behavior_is_unchanged():
    response = signed_webhook_post(
        TestClient(main.app),
        json_body=[],
    )
    assert response.status_code == 400
    assert response.json() == {"detail": "Invalid WhatsApp webhook payload"}


def test_message_failure_rolls_back_new_lead_and_assignment(monkeypatch):
    cursor = FakeCursor(fail_message_insert=True)
    connection = install_connection(monkeypatch, cursor)

    response = signed_webhook_post(
        TestClient(main.app),
        json_body=payload(),
    )

    assert response.status_code == 500
    assert connection.commits == 0
    assert connection.rollbacks == 1


class WhatsAppAPIResponse:
    def __init__(self, ok=True, body=None):
        self.ok = ok
        self.body = body or {"messages": [{"id": "wamid.reply-1"}]}

    def json(self):
        return self.body


def configure_auto_reply(monkeypatch, cursor):
    connection = install_connection(monkeypatch, cursor)
    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", "test-phone-id")
    monkeypatch.setenv("WHATSAPP_ACCESS_TOKEN", "test-token")
    monkeypatch.setenv("WHATSAPP_INITIAL_AUTO_REPLY_ENABLED", "true")
    return connection


@pytest.mark.parametrize("revocation_exists", [True, False])
def test_initial_auto_reply_revocation_check_is_campaign_scoped_and_renewable(
    monkeypatch,
    revocation_exists,
):
    cursor = FakeCursor()
    cursor.staff_revocation_exists = revocation_exists
    install_connection(monkeypatch, cursor)

    result = whatsapp_webhook._common_reply_has_staff_revocation({
        "lead_id": 42,
        "phone": "919876543210",
    })

    check = next(
        values for kind, values in cursor.records
        if kind == "staff_revocation_check"
    )
    assert result is revocation_exists
    assert check["params"] == {"lead_id": 42, "phone": "919876543210"}
    normalized_query = " ".join(check["query"].split())
    assert "renewed.campaign_id = revoked.campaign_id" in normalized_query
    assert "renewed.source_type = 'customer_consent_form'" in normalized_query
    assert "(renewed.event_at, renewed.event_id) >" in normalized_query


def test_automated_message_flags_default_to_disabled(monkeypatch):
    monkeypatch.delenv("WHATSAPP_INITIAL_AUTO_REPLY_ENABLED", raising=False)
    monkeypatch.delenv("WHATSAPP_CUSTOMER_FOLLOWUP_ENABLED", raising=False)

    assert config.whatsapp_initial_auto_reply_enabled() is False
    assert config.whatsapp_customer_followup_enabled() is False


@pytest.mark.parametrize("followups_enabled", ["false", "true"])
def test_initial_auto_reply_disabled_never_sends_independent_of_followups(
    monkeypatch,
    followups_enabled,
):
    cursor = FakeCursor()
    configure_auto_reply(monkeypatch, cursor)
    monkeypatch.setenv("WHATSAPP_INITIAL_AUTO_REPLY_ENABLED", "false")
    monkeypatch.setenv(
        "WHATSAPP_CUSTOMER_FOLLOWUP_ENABLED",
        followups_enabled,
    )
    requests_sent = []
    monkeypatch.setattr(
        whatsapp_webhook.requests,
        "post",
        lambda *_args, **_kwargs: requests_sent.append(1),
    )

    response = signed_webhook_post(
        TestClient(main.app),
        json_body=payload(),
    )

    assert response.status_code == 200
    assert requests_sent == []
    assert cursor.auto_reply_leads == set()
    assert any(kind == "message" for kind, _ in cursor.records)


def test_initial_auto_reply_flag_is_rechecked_before_meta_send(monkeypatch):
    cursor = FakeCursor()
    configure_auto_reply(monkeypatch, cursor)
    enabled_checks = iter([True, True, False])
    monkeypatch.setattr(
        whatsapp_webhook,
        "whatsapp_initial_auto_reply_enabled",
        lambda: next(enabled_checks),
    )
    requests_sent = []
    monkeypatch.setattr(
        whatsapp_webhook.requests,
        "post",
        lambda *_args, **_kwargs: requests_sent.append(1),
    )

    asyncio.run(
        whatsapp_webhook._send_common_reply({
            "lead_id": 42,
            "sales_person_id": 7,
            "phone": "919876543210",
            "message_id": "wamid.inbound-1",
            "customer_message_at": datetime.now(timezone.utc),
        })
    )

    assert requests_sent == []
    assert any(kind == "send_started" for kind, _ in cursor.records)
    assert [
        values["status"] for kind, values in cursor.records
        if kind == "auto_reply_status"
    ] == ["failed"]


def test_initial_auto_reply_fails_safely_without_graph_version(monkeypatch):
    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", "test-phone-id")
    monkeypatch.setenv("WHATSAPP_ACCESS_TOKEN", "test-token")
    monkeypatch.setenv("WHATSAPP_INITIAL_AUTO_REPLY_ENABLED", "true")
    monkeypatch.setattr(
        whatsapp_webhook,
        "_common_reply_has_staff_revocation",
        lambda _claim: False,
    )
    monkeypatch.setattr(
        whatsapp_webhook,
        "_common_reply_has_global_opt_out",
        lambda _claim: False,
    )
    monkeypatch.setattr(
        whatsapp_webhook,
        "_mark_common_reply_send_started",
        lambda _lead_id: True,
    )

    def missing_version():
        raise RuntimeError("WHATSAPP_GRAPH_API_VERSION is not configured")

    monkeypatch.setattr(
        whatsapp_webhook,
        "whatsapp_graph_api_version",
        missing_version,
    )
    statuses = []
    requests_sent = []
    monkeypatch.setattr(
        whatsapp_webhook,
        "_set_common_reply_status",
        lambda _lead_id, status: statuses.append(status),
    )
    monkeypatch.setattr(
        whatsapp_webhook.requests,
        "post",
        lambda *_args, **_kwargs: requests_sent.append(1),
    )

    asyncio.run(
        whatsapp_webhook._send_common_reply({
            "lead_id": 42,
            "phone": "919876543210",
            "customer_message_at": datetime.now(timezone.utc),
        })
    )

    assert statuses == ["failed"]
    assert requests_sent == []


def test_initial_auto_reply_is_blocked_by_unresolved_staff_revocation(
    monkeypatch,
):
    cursor = FakeCursor()
    configure_auto_reply(monkeypatch, cursor)
    monkeypatch.setattr(
        whatsapp_webhook,
        "_common_reply_has_staff_revocation",
        lambda _claim: True,
    )
    monkeypatch.setattr(
        whatsapp_webhook,
        "_common_reply_has_global_opt_out",
        lambda _claim: False,
    )
    monkeypatch.setattr(
        whatsapp_webhook,
        "_mark_common_reply_send_started",
        lambda _lead_id: pytest.fail("revoked auto-reply was claimed"),
    )
    requests_sent = []
    monkeypatch.setattr(
        whatsapp_webhook.requests,
        "post",
        lambda *_args, **_kwargs: requests_sent.append(1),
    )
    statuses = []
    monkeypatch.setattr(
        whatsapp_webhook,
        "_set_common_reply_status",
        lambda _lead_id, status: statuses.append(status),
    )

    asyncio.run(
        whatsapp_webhook._send_common_reply({
            "lead_id": 42,
            "sales_person_id": 7,
            "phone": "919876543210",
            "message_id": "wamid.inbound-revoked",
            "customer_message_at": datetime.now(timezone.utc),
        })
    )

    assert statuses == ["failed"]
    assert requests_sent == []


@pytest.mark.parametrize(
    "timestamp",
    [
        "1725559200",
        None,
        "not-a-timestamp",
        "",
        "-1",
        "1793404801",
    ],
    ids=(
        "stale",
        "missing",
        "malformed",
        "empty",
        "negative",
        "future",
    ),
)
def test_initial_auto_reply_rejects_unverifiable_or_out_of_window_timestamp(
    monkeypatch,
    timestamp,
):
    now = datetime(2026, 10, 30, 0, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(whatsapp_webhook, "_utc_now", lambda: now)
    cursor = FakeCursor()
    configure_auto_reply(monkeypatch, cursor)
    requests_sent = []
    monkeypatch.setattr(
        whatsapp_webhook.requests,
        "post",
        lambda *_args, **_kwargs: requests_sent.append(1),
    )

    response = signed_webhook_post(
        TestClient(main.app),
        json_body=payload(timestamp=timestamp),
    )

    assert response.status_code == 200
    assert requests_sent == []
    assert cursor.auto_reply_leads == set()
    assert not any(kind == "auto_reply_claim" for kind, _ in cursor.records)
    assert any(kind == "message" for kind, _ in cursor.records)


@pytest.mark.parametrize(
    ("age", "eligible"),
    [
        (timedelta(hours=23, minutes=59, seconds=59), True),
        (timedelta(hours=24), False),
        (timedelta(hours=24, seconds=1), False),
    ],
    ids=("just-inside-window", "exact-boundary", "just-outside-window"),
)
def test_initial_auto_reply_uses_exact_24_hour_boundary(
    monkeypatch,
    age,
    eligible,
):
    now = datetime(2026, 10, 30, 0, 0, tzinfo=timezone.utc)
    message_at = now - age
    monkeypatch.setattr(whatsapp_webhook, "_utc_now", lambda: now)
    cursor = FakeCursor()
    configure_auto_reply(monkeypatch, cursor)
    requests_sent = []
    monkeypatch.setattr(
        whatsapp_webhook.requests,
        "post",
        lambda *_args, **_kwargs: (
            requests_sent.append(1) or WhatsAppAPIResponse()
        ),
    )

    response = signed_webhook_post(
        TestClient(main.app),
        json_body=payload(timestamp=str(int(message_at.timestamp()))),
    )

    assert response.status_code == 200
    assert len(requests_sent) == int(eligible)
    assert bool(cursor.auto_reply_leads) is eligible


def test_delayed_webhook_is_checked_again_immediately_before_send(monkeypatch):
    now = datetime(2026, 10, 30, 0, 0, tzinfo=timezone.utc)
    check_times = iter((now, now + timedelta(minutes=2)))
    monkeypatch.setattr(
        whatsapp_webhook,
        "_utc_now",
        lambda: next(check_times),
    )
    cursor = FakeCursor()
    configure_auto_reply(monkeypatch, cursor)
    requests_sent = []
    monkeypatch.setattr(
        whatsapp_webhook.requests,
        "post",
        lambda *_args, **_kwargs: requests_sent.append(1),
    )
    message_at = now - timedelta(hours=23, minutes=59)

    response = signed_webhook_post(
        TestClient(main.app),
        json_body=payload(timestamp=str(int(message_at.timestamp()))),
    )

    assert response.status_code == 200
    assert requests_sent == []
    assert cursor.auto_reply_leads == {100}
    assert [
        values["status"] for kind, values in cursor.records
        if kind == "auto_reply_status"
    ] == ["failed"]


def test_provider_timestamp_validation_is_strict_and_bounded():
    now = datetime(2026, 11, 1, 14, 30, tzinfo=timezone.utc)
    valid_old_timestamp = int((now - timedelta(days=30)).timestamp())
    assert whatsapp_webhook._provider_message_datetime(
        valid_old_timestamp,
        now=now,
    ) == datetime.fromtimestamp(valid_old_timestamp, tz=timezone.utc)
    assert whatsapp_webhook._provider_message_datetime(
        str(int((now + timedelta(minutes=5)).timestamp())),
        now=now,
    ) == now + timedelta(minutes=5)

    for invalid in (
        True,
        -1,
        -1700000000,
        "-1",
        "-1700000000",
        1700000000.5,
        "1700000000.5",
        "not-a-timestamp",
        "99999999999999999999",
        int((now + timedelta(minutes=5, seconds=1)).timestamp()),
    ):
        assert whatsapp_webhook._provider_message_datetime(
            invalid,
            now=now,
        ) is None


def test_first_assigned_customer_message_gets_one_common_reply(monkeypatch):
    cursor = FakeCursor()
    configure_auto_reply(monkeypatch, cursor)
    requests_sent = []

    def send(url, **kwargs):
        requests_sent.append((url, kwargs))
        return WhatsAppAPIResponse()

    monkeypatch.setattr(whatsapp_webhook.requests, "post", send)
    client = TestClient(main.app)

    first = signed_webhook_post(client, json_body=payload())
    second = signed_webhook_post(
        client,
        json_body=payload(message_id="wamid.message-2",
                          text="Another question"),
    )

    assert first.status_code == second.status_code == 200
    assert first.json()["stored_messages"] == 1
    assert second.json()["stored_messages"] == 1
    assert len(requests_sent) == 1
    assert requests_sent[0][1]["json"]["text"]["body"] == (
        whatsapp_webhook.COMMON_AUTOMATIC_REPLY
    )
    outbound = [
        values for kind, values in cursor.records
        if kind == "message"
        and values["messages"].startswith(
            whatsapp_webhook.OUTGOING_MESSAGE_MARKER
        )
    ]
    assert len(outbound) == 1
    assert outbound[0]["lead_id"] == 100
    assert outbound[0]["sales_person_id"] == 7
    assert cursor.auto_reply_leads == {100}
    assert [
        values["status"] for kind, values in cursor.records
        if kind == "auto_reply_status"
    ] == ["replied"]
    accepted_reply = next(
        values for kind, values in cursor.records
        if kind == "auto_reply_status"
    )
    assert accepted_reply["provider_message_id"] == "wamid.reply-1"
    assert accepted_reply["accepted_at"] is not None


def test_existing_lead_never_gets_new_lead_welcome_after_assignment(monkeypatch):
    cursor = FakeCursor(leads={"919876543210": 42})
    configure_auto_reply(monkeypatch, cursor)
    requests_sent = []
    monkeypatch.setattr(
        whatsapp_webhook.requests,
        "post",
        lambda *_args, **_kwargs: (
            requests_sent.append(1) or WhatsAppAPIResponse()
        ),
    )
    client = TestClient(main.app)

    unassigned = signed_webhook_post(client, json_body=payload())
    cursor.assignments[42] = 9
    assigned = signed_webhook_post(
        client,
        json_body=payload(message_id="wamid.message-2"),
    )

    assert unassigned.status_code == assigned.status_code == 200
    assert unassigned.json()["stored_messages"] == 1
    assert assigned.json()["stored_messages"] == 1
    assert requests_sent == []
    assert cursor.auto_reply_leads == set()
    assert not any(kind == "auto_reply_claim" for kind, _ in cursor.records)


def test_confirmed_initial_reply_does_not_schedule_customer_followups(
    monkeypatch,
):
    cursor = FakeCursor()
    configure_auto_reply(monkeypatch, cursor)
    monkeypatch.setenv("WHATSAPP_CUSTOMER_FOLLOWUP_ENABLED", "true")
    requests_sent = []

    def fake_post(*_args, **_kwargs):
        requests_sent.append(1)
        return WhatsAppAPIResponse(
            body={"messages": [{"id": "wamid.initial-accepted"}]}
        )

    monkeypatch.setattr(whatsapp_webhook.requests, "post", fake_post)

    response = signed_webhook_post(TestClient(main.app), json_body=payload())

    assert response.status_code == 200
    assert requests_sent == [1]
    kinds = [kind for kind, _values in cursor.records]
    assert "auto_reply_status" in kinds, kinds
    assert not any(
        kind in {"campaign_lookup", "followup_sequence", "followup_stage"}
        for kind in kinds
    )


def test_confirmed_acceptance_persistence_failure_is_recorded_unknown_and_not_retried(
    monkeypatch,
):
    cursor = FakeCursor()
    configure_auto_reply(monkeypatch, cursor)
    requests_sent = []
    monkeypatch.setattr(
        whatsapp_webhook.requests,
        "post",
        lambda *_args, **_kwargs: (
            requests_sent.append(1) or WhatsAppAPIResponse()
        ),
    )

    def fail_local_persistence(*_args, **_kwargs):
        raise psycopg.OperationalError("simulated local persistence failure")

    monkeypatch.setattr(
        whatsapp_webhook,
        "_store_common_reply",
        fail_local_persistence,
    )
    client = TestClient(main.app)

    first = signed_webhook_post(client, json_body=payload())
    duplicate = signed_webhook_post(client, json_body=payload())

    assert first.status_code == 500
    assert duplicate.status_code == 200
    assert requests_sent == [1]
    reconciliation = next(
        values for kind, values in cursor.records
        if kind == "auto_reply_status"
        and values.get("provider_message_id") == "wamid.reply-1"
    )
    assert reconciliation["status"] == "unknown"
    assert reconciliation["accepted_at"] is not None
    assert not any(
        kind == "followup_sequence" for kind, _ in cursor.records
    )


def test_confirmed_acceptance_fallback_failure_does_not_retry(monkeypatch):
    cursor = FakeCursor()
    configure_auto_reply(monkeypatch, cursor)
    requests_sent = []
    monkeypatch.setattr(
        whatsapp_webhook.requests,
        "post",
        lambda *_args, **_kwargs: (
            requests_sent.append(1) or WhatsAppAPIResponse()
        ),
    )

    def fail_persistence(*_args, **_kwargs):
        raise psycopg.OperationalError("simulated database failure")

    monkeypatch.setattr(
        whatsapp_webhook,
        "_store_common_reply",
        fail_persistence,
    )
    monkeypatch.setattr(
        whatsapp_webhook,
        "_record_unreconciled_common_reply_acceptance",
        fail_persistence,
    )
    client = TestClient(main.app)

    first = signed_webhook_post(client, json_body=payload())
    duplicate = signed_webhook_post(
        client,
        json_body=payload(message_id="wamid.message-after-claim"),
    )

    assert first.status_code == 500
    assert duplicate.status_code == 200
    assert requests_sent == [1]
    assert any(kind == "send_started" for kind, _ in cursor.records)
    assert not any(
        values.get("provider_message_id") == "wamid.reply-1"
        for kind, values in cursor.records
        if kind == "auto_reply_status"
    )


def test_process_interruption_after_acceptance_never_retries(monkeypatch):
    cursor = FakeCursor()
    configure_auto_reply(monkeypatch, cursor)
    requests_sent = []
    monkeypatch.setattr(
        whatsapp_webhook.requests,
        "post",
        lambda *_args, **_kwargs: (
            requests_sent.append(1) or WhatsAppAPIResponse()
        ),
    )
    original_to_thread = asyncio.to_thread

    async def interrupt_before_persistence(function, *args, **kwargs):
        if function is whatsapp_webhook._store_common_reply:
            raise asyncio.CancelledError
        return await original_to_thread(function, *args, **kwargs)

    monkeypatch.setattr(
        whatsapp_webhook.asyncio,
        "to_thread",
        interrupt_before_persistence,
    )
    client = TestClient(main.app, raise_server_exceptions=False)

    interrupted = signed_webhook_post(client, json_body=payload())
    duplicate = signed_webhook_post(client, json_body=payload())

    assert interrupted.status_code == 500
    assert duplicate.status_code == 200
    assert requests_sent == [1]
    assert any(kind == "send_started" for kind, _ in cursor.records)
    assert not any(
        values.get("provider_message_id") == "wamid.reply-1"
        for kind, values in cursor.records
        if kind == "auto_reply_status"
    )


def test_disabled_feature_does_not_schedule_followup_after_initial_reply(
    monkeypatch,
):
    cursor = FakeCursor(leads={"919876543210": 42})
    cursor.assignments[42] = 9
    configure_auto_reply(monkeypatch, cursor)
    monkeypatch.setenv("WHATSAPP_CUSTOMER_FOLLOWUP_ENABLED", "false")
    monkeypatch.setattr(
        whatsapp_webhook.requests,
        "post",
        lambda *_args, **_kwargs: WhatsAppAPIResponse(),
    )

    response = signed_webhook_post(TestClient(main.app), json_body=payload())

    assert response.status_code == 200
    assert not any(
        kind == "followup_sequence" for kind, _values in cursor.records
    )


def test_duplicate_webhook_delivery_is_idempotent(monkeypatch):
    cursor = FakeCursor()
    configure_auto_reply(monkeypatch, cursor)
    requests_sent = []
    monkeypatch.setattr(
        whatsapp_webhook.requests,
        "post",
        lambda *_args, **_kwargs: (
            requests_sent.append(1) or WhatsAppAPIResponse()
        ),
    )
    client = TestClient(main.app)

    first = signed_webhook_post(client, json_body=payload())
    duplicate = signed_webhook_post(client, json_body=payload())

    assert first.status_code == duplicate.status_code == 200
    assert first.json()["stored_messages"] == 1
    assert duplicate.json()["stored_messages"] == 0
    assert requests_sent == [1]
    assert not any(kind == "followups_cancelled" for kind, _ in cursor.records)
    assert len(cursor.auto_reply_leads) == 1


def test_customer_reply_is_captured_without_followup_updates(monkeypatch):
    cursor = FakeCursor(leads={"919876543210": 42})
    cursor.assignments[42] = 9
    install_connection(monkeypatch, cursor)

    response = signed_webhook_post(
        TestClient(main.app),
        json_body=payload(text="I have another question"),
    )

    assert response.status_code == 200
    assert any(kind == "message" for kind, _ in cursor.records)
    assert not any(kind == "followups_cancelled" for kind, _ in cursor.records)


@pytest.mark.parametrize(
    "timestamp",
    [
        None,
        "not-a-timestamp",
        "1700000000.5",
        1700000000.5,
        True,
        "99999999999999999999",
        str(int(datetime.now(timezone.utc).timestamp()) + 3600),
    ],
)
def test_unknown_provider_timestamp_cancels_followups_safely(
    monkeypatch, timestamp
):
    cursor = FakeCursor(leads={"919876543210": 42})
    cursor.assignments[42] = 9
    cursor.followup_sequences.append({
        "sequence_id": 1,
        "lead_id": 42,
        "started_at": datetime.now(timezone.utc) - timedelta(minutes=1),
        "status": "active",
    })
    cursor.followup_stages.extend([
        {"sequence_id": 1, "status": "pending"},
        {"sequence_id": 1, "status": "processing"},
    ])
    install_connection(monkeypatch, cursor)
    payload_timestamp = timestamp
    response = signed_webhook_post(
        TestClient(main.app),
        json_body=payload(timestamp=payload_timestamp),
    )

    assert response.status_code == 200
    stored = next(
        values for kind, values in cursor.records
        if kind == "processed_message"
    )
    assert stored["provider_event_at"] is None
    assert any(kind == "followups_cancelled" for kind, _ in cursor.records)
    assert cursor.followup_sequences[0]["status"] == "cancelled"
    assert [stage["status"] for stage in cursor.followup_stages] == [
        "cancelled",
        "cancelled",
    ]
    assert all(
        stage["reason"] == "unknown_inbound_event_time"
        for stage in cursor.followup_stages
    )


def test_customer_reply_cancels_only_cycles_started_before_the_reply(
    monkeypatch,
):
    cursor = FakeCursor(leads={"919876543210": 42})
    cursor.assignments[42] = 9
    sequence_started = datetime.now(timezone.utc) - timedelta(minutes=5)
    cursor.followup_sequences.append({
        "sequence_id": 1,
        "lead_id": 42,
        "started_at": sequence_started,
        "status": "active",
    })
    cursor.followup_stages.extend([
        {"sequence_id": 1, "status": "pending"},
        {"sequence_id": 1, "status": "pending"},
    ])
    install_connection(monkeypatch, cursor)
    client = TestClient(main.app)

    old_event = signed_webhook_post(
        client,
        json_body=payload(
            timestamp=str(
                int((sequence_started - timedelta(minutes=1)).timestamp())),
            message_id="wamid.old-event",
        ),
    )
    assert old_event.status_code == 200
    new_event = signed_webhook_post(
        client,
        json_body=payload(
            timestamp=str(int(datetime.now(timezone.utc).timestamp())),
            message_id="wamid.new-event",
        ),
    )
    assert new_event.status_code == 200
    assert cursor.followup_sequences[0]["status"] == "cancelled"
    assert [stage["status"] for stage in cursor.followup_stages] == [
        "cancelled",
        "cancelled",
    ]
    assert sum(
        kind == "followups_cancelled" for kind, _ in cursor.records
    ) == 1


def test_duplicate_delivery_preserves_first_event_timestamp(
    monkeypatch, caplog
):
    cursor = FakeCursor(leads={"919876543210": 42})
    cursor.assignments[42] = 9
    install_connection(monkeypatch, cursor)
    client = TestClient(main.app)
    original_timestamp = str(
        int(datetime.now(timezone.utc).timestamp()) - 60
    )

    first = signed_webhook_post(
        client,
        json_body=payload(timestamp=original_timestamp),
    )
    first_row = next(
        values for kind, values in cursor.records
        if kind == "processed_message"
    )
    original_ingested_at = first_row["ingested_at"]
    conflicting_duplicate = signed_webhook_post(
        client,
        json_body=payload(
            timestamp=str(int(original_timestamp) + 1),
            text="Changed duplicate content",
        ),
    )

    assert first.status_code == conflicting_duplicate.status_code == 200
    assert conflicting_duplicate.json()["stored_messages"] == 0
    assert first_row["provider_event_at"] == datetime.fromtimestamp(
        int(original_timestamp), tz=timezone.utc
    )
    assert first_row["ingested_at"] == original_ingested_at
    assert sum(
        kind == "processed_message" for kind, _ in cursor.records
    ) == 1
    assert not any(kind == "followups_cancelled" for kind, _ in cursor.records)
    assert "Conflicting duplicate verified WhatsApp event ignored" in caplog.text
    assert "Changed duplicate content" not in caplog.text


def test_whatsapp_opt_out_is_stored_and_still_blocks_immediate_reply(
    monkeypatch,
):
    cursor = FakeCursor(leads={"919876543210": 42})
    cursor.assignments[42] = 9
    configure_auto_reply(monkeypatch, cursor)
    requests_sent = []
    monkeypatch.setattr(
        whatsapp_webhook.requests,
        "post",
        lambda *_args, **_kwargs: (
            requests_sent.append(1) or WhatsAppAPIResponse()
        ),
    )

    first = signed_webhook_post(
        TestClient(main.app),
        json_body=payload(text="Hello CRM"),
    )
    stop = signed_webhook_post(
        TestClient(main.app),
        json_body=payload(text="STOP", message_id="wamid.stop-after-first"),
    )

    assert first.status_code == stop.status_code == 200
    inbound = [
        values for kind, values in cursor.records
        if kind == "message" and values["messages"] == "STOP"
    ]
    assert len(inbound) == 1
    assert inbound[0]["message_lead_id"] == 42
    assert sum(kind == "customer_stop" for kind, _ in cursor.records) == 1
    assert requests_sent == []


def test_unassigned_lead_is_stored_but_not_replied(monkeypatch):
    cursor = FakeCursor(leads={"919876543210": 42})
    configure_auto_reply(monkeypatch, cursor)
    requests_sent = []
    monkeypatch.setattr(
        whatsapp_webhook.requests,
        "post",
        lambda *_args, **_kwargs: requests_sent.append(1),
    )

    response = signed_webhook_post(
        TestClient(main.app),
        json_body=payload(),
    )

    assert response.status_code == 200
    assert response.json()["stored_messages"] == 1
    assert requests_sent == []
    assert cursor.auto_reply_leads == set()


def test_own_account_message_is_ignored(monkeypatch):
    cursor = FakeCursor()
    configure_auto_reply(monkeypatch, cursor)
    requests_sent = []
    monkeypatch.setattr(
        whatsapp_webhook.requests,
        "post",
        lambda *_args, **_kwargs: requests_sent.append(1),
    )

    response = signed_webhook_post(
        TestClient(main.app),
        json_body=payload(
            phone="15550000000",
            business_phone="15550000000",
        ),
    )

    assert response.status_code == 200
    assert response.json()["stored_messages"] == 0
    assert cursor.records == []
    assert requests_sent == []


def test_message_without_platform_id_is_not_auto_replied(monkeypatch):
    cursor = FakeCursor(leads={"919876543210": 42})
    cursor.assignments[42] = 9
    configure_auto_reply(monkeypatch, cursor)
    requests_sent = []
    monkeypatch.setattr(
        whatsapp_webhook.requests,
        "post",
        lambda *_args, **_kwargs: requests_sent.append(1),
    )

    response = signed_webhook_post(
        TestClient(main.app),
        json_body=payload(message_id=None),
    )

    assert response.status_code == 200
    assert response.json()["stored_messages"] == 1
    assert requests_sent == []
    assert cursor.auto_reply_leads == set()


def test_duplicate_message_without_platform_id_is_deduplicated_by_fingerprint(
    monkeypatch,
):
    cursor = FakeCursor(leads={"919876543210": 42})
    cursor.assignments[42] = 9
    configure_auto_reply(monkeypatch, cursor)

    client = TestClient(main.app)
    first = signed_webhook_post(
        client,
        json_body=payload(message_id=None, timestamp="1793130000"),
    )
    duplicate = signed_webhook_post(
        client,
        json_body=payload(message_id=None, timestamp="1793130000"),
    )

    assert first.status_code == duplicate.status_code == 200
    assert first.json()["stored_messages"] == 1
    assert duplicate.json()["stored_messages"] == 0
    assert len([row for row in cursor.records if row[0] == "message"]) == 1
    assert cursor.auto_reply_leads == set()


class SharedWhatsAppStore:
    def __init__(self):
        self.lock = Lock()
        self.leads = {"919876543210": 42}
        self.assignments = {42: 9}
        self.processed_ids = set()
        self.auto_reply_leads = set()
        self.records = []
        self.statuses = {}


class SharedWhatsAppCursor:
    def __init__(self, store):
        self.store = store
        self.result = None
        self.rows = []

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def execute(self, query, params=None):
        values = params or {}
        with self.store.lock:
            if "pg_advisory_xact_lock" in query:
                self.result = None
            elif (
                "WHERE phone = %(phone)s" in query
                and "FROM public.leads" in query
            ):
                self.rows = [
                    (lead_id,)
                    for stored_phone, lead_id in self.store.leads.items()
                    if stored_phone == values["phone"]
                    or f"+{stored_phone}" == f"+{values['phone']}"
                ]
            elif (
                "SELECT lead_id, phone, canonical_phone" in query
                and "FROM public.leads" in query
            ):
                self.rows = [
                    (lead_id, f"+{phone}", f"+{phone}")
                    for phone, lead_id in self.store.leads.items()
                ]
            elif "is_whatsapp_opt_out_message" in query:
                is_opt_out = _fake_opt_out_classification(
                    values["message_type"],
                    values["message_text"],
                )
                self.store.records.append((
                    "opt_out_classification",
                    values | {"is_opt_out": is_opt_out},
                ))
                self.result = (is_opt_out,)
            elif "record_verified_whatsapp_inbound" in query:
                message_id = values["message_id"]
                if message_id in self.store.processed_ids:
                    self.result = (False,)
                else:
                    self.store.processed_ids.add(message_id)
                    message_text = values["message_text"]
                    self.store.records.append(
                        (
                            "processed_message",
                            values | {
                                "provider_message_id": message_id,
                                "message_content_sha256": (
                                    hashlib.sha256(
                                        message_text.encode("utf-8")
                                    ).hexdigest()
                                    if message_text is not None else None
                                ),
                                "ingested_at": datetime.now(timezone.utc),
                                "opt_out_detected":
                                    _fake_opt_out_classification(
                                        values["message_type"],
                                        message_text,
                                )
                            },
                        )
                    )
                    self.result = (True,)
            elif (
                "SELECT sender_e164, provider_message_id, message_type"
                in query
            ):
                inbound = next(
                    (
                        message_values
                        for kind, message_values in self.store.records
                        if kind == "processed_message"
                        and message_values["message_id"] == values["message_id"]
                    ),
                    None,
                )
                self.result = (
                    (
                        inbound["sender_e164"],
                        inbound["provider_message_id"],
                        inbound["message_type"],
                        inbound["message_content_sha256"],
                        inbound["provider_event_at"],
                    )
                    if inbound is not None else None
                )
            elif "INSERT INTO public.whatsapp_processed_messages" in query:
                message_id = values["message_id"]
                if message_id in self.store.processed_ids:
                    self.result = None
                else:
                    self.store.processed_ids.add(message_id)
                    self.result = (message_id,)
            elif "link_verified_whatsapp_message" in query:
                self.store.records.append(("message_link", values))
                self.result = (True,)
            elif "record_whatsapp_customer_stop" in query:
                self.store.records.append(("customer_stop", values))
                self.result = ("revoked",)
            elif (
                "whatsapp_consent_global_opt_outs" in query
                and "SELECT EXISTS" in query
            ):
                self.result = (
                    any(
                        kind == "customer_stop"
                        for kind, _ in self.store.records
                    ),
                )
            elif (
                "whatsapp_consent_events AS revoked" in query
                and "SELECT EXISTS" in query
            ):
                self.result = (False,)
            elif "WITH cancelled_sequences AS" in query:
                self.store.records.append(("followups_cancelled", values))
            elif "INSERT INTO public.whatsapp_common_auto_replies" in query:
                lead_id = values["lead_id"]
                if lead_id in self.store.auto_reply_leads:
                    self.result = None
                else:
                    self.store.auto_reply_leads.add(lead_id)
                    self.store.statuses[lead_id] = "processing"
                    self.result = (lead_id,)
            elif (
                "UPDATE public.whatsapp_common_auto_replies" in query
                and "send_started_at = clock_timestamp()" in query
            ):
                self.store.records.append(("send_started", values))
                self.result = (values["lead_id"],)
            elif "UPDATE public.whatsapp_common_auto_replies" in query:
                status = values.get("status")
                if status is None and "status = 'replied'" in query:
                    status = "replied"
                if status is None and "status = 'unknown'" in query:
                    status = "unknown"
                if status is None and "status = 'failed'" in query:
                    status = "failed"
                self.store.statuses[values["lead_id"]] = status
                if "RETURNING lead_id" in query:
                    self.result = (values["lead_id"],)
            elif (
                "SELECT received_at" in query
                and "whatsapp_processed_messages" in query
            ):
                inbound = next(
                    (
                        message_values
                        for kind, message_values in self.store.records
                        if kind == "processed_message"
                        and message_values["message_id"]
                        == values["message_id"]
                    ),
                    None,
                )
                self.result = (
                    (inbound["received_at"],)
                    if inbound is not None
                    else None
                )
            elif "SELECT campaign_id" in query:
                self.result = (77,)
            elif "FROM public.market_sources" in query:
                self.result = (4,)
            elif (
                "INSERT INTO public.whatsapp_customer_followup_sequences"
                in query
            ):
                self.store.records.append(("followup_sequence", values))
                self.result = (900,)
            elif (
                "INSERT INTO public.whatsapp_customer_followup_stages"
                in query
            ):
                self.store.records.append(("followup_stage", values))
            elif "UPDATE public.leads" in query:
                self.store.records.append(("lead_update", values))
            elif "SELECT la.user_id" in query:
                user_id = self.store.assignments.get(values["lead_id"])
                self.result = (user_id,) if user_id is not None else None
            elif "FROM public.leads" in query and "FOR UPDATE" in query:
                self.result = (values["lead_id"],)
            elif "INSERT INTO public.lead_messages" in query:
                self.store.records.append(("message", values))
                self.result = (1,)
            else:
                raise AssertionError(f"Unexpected SQL: {query}")

    def fetchone(self):
        result, self.result = self.result, None
        return result

    def fetchall(self):
        rows, self.rows = self.rows, []
        return rows


class SharedWhatsAppConnection:
    def __init__(self, store):
        self.store = store

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def cursor(self):
        return SharedWhatsAppCursor(self.store)

    def commit(self):
        return None

    def rollback(self):
        return None


def test_concurrent_messages_for_one_lead_send_at_most_one_reply(monkeypatch):
    store = SharedWhatsAppStore()
    monkeypatch.setattr(
        whatsapp_webhook,
        "_database_connection",
        lambda: SharedWhatsAppConnection(store),
    )
    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", "test-phone-id")
    monkeypatch.setenv("WHATSAPP_ACCESS_TOKEN", "test-token")
    monkeypatch.setenv("WHATSAPP_INITIAL_AUTO_REPLY_ENABLED", "true")
    requests_sent = []
    request_lock = Lock()

    def send(*_args, **_kwargs):
        with request_lock:
            requests_sent.append(1)
        return WhatsAppAPIResponse()

    monkeypatch.setattr(whatsapp_webhook.requests, "post", send)

    def deliver(index):
        with TestClient(main.app) as client:
            return signed_webhook_post(
                client,
                json_body=payload(message_id=f"wamid.concurrent-{index}"),
            )

    with ThreadPoolExecutor(max_workers=8) as executor:
        responses = list(executor.map(deliver, range(8)))

    assert all(response.status_code == 200 for response in responses)
    assert requests_sent == []
    assert store.auto_reply_leads == set()
    assert store.statuses == {}
    assert sum(
        1 for kind, values in store.records
        if kind == "message"
        and values["messages"].startswith(
            whatsapp_webhook.OUTGOING_MESSAGE_MARKER
        )
    ) == 0


def test_concurrent_duplicate_opt_out_deliveries_are_idempotent(monkeypatch):
    store = SharedWhatsAppStore()
    monkeypatch.setattr(
        whatsapp_webhook,
        "_database_connection",
        lambda: SharedWhatsAppConnection(store),
    )
    monkeypatch.setenv("WHATSAPP_INITIAL_AUTO_REPLY_ENABLED", "true")
    requests_sent = []
    monkeypatch.setattr(
        whatsapp_webhook.requests,
        "post",
        lambda *_args, **_kwargs: requests_sent.append(1),
    )

    def deliver(_index):
        with TestClient(main.app) as client:
            return signed_webhook_post(
                client,
                json_body=payload(
                    text="Please stop contacting me",
                    message_id="wamid.concurrent-stop",
                ),
            )

    with ThreadPoolExecutor(max_workers=8) as executor:
        responses = list(executor.map(deliver, range(8)))

    assert all(response.status_code == 200 for response in responses)
    assert sum(response.json()["stored_messages"]
               for response in responses) == 1
    assert sum(
        kind == "customer_stop" for kind, _ in store.records
    ) == 1
    assert requests_sent == []


@pytest.mark.parametrize(
    ("api_response", "expected_status"),
    [
        (WhatsAppAPIResponse(ok=False), "failed"),
        (WhatsAppAPIResponse(body={"unexpected": True}), "unknown"),
    ],
)
def test_api_failure_status_is_safe_and_not_retried(
    monkeypatch,
    api_response,
    expected_status,
):
    cursor = FakeCursor()
    configure_auto_reply(monkeypatch, cursor)
    requests_sent = []
    monkeypatch.setattr(
        whatsapp_webhook.requests,
        "post",
        lambda *_args, **_kwargs: (
            requests_sent.append(1) or api_response
        ),
    )
    client = TestClient(main.app)

    first = signed_webhook_post(client, json_body=payload())
    duplicate = signed_webhook_post(client, json_body=payload())

    assert first.status_code == duplicate.status_code == 200
    assert requests_sent == [1]
    status_updates = [
        values for kind, values in cursor.records
        if kind == "auto_reply_status"
    ]
    assert status_updates[-1]["status"] == expected_status
    assert not any(
        kind in {"followup_sequence", "followup_stage"}
        for kind, _values in cursor.records
    )


def test_timeout_is_unknown_and_does_not_retry(monkeypatch):
    cursor = FakeCursor()
    configure_auto_reply(monkeypatch, cursor)
    requests_sent = []

    def timeout(*_args, **_kwargs):
        requests_sent.append(1)
        raise whatsapp_webhook.requests.Timeout("mock timeout")

    monkeypatch.setattr(whatsapp_webhook.requests, "post", timeout)
    client = TestClient(main.app)

    first = signed_webhook_post(client, json_body=payload())
    duplicate = signed_webhook_post(client, json_body=payload())

    assert first.status_code == duplicate.status_code == 200
    assert requests_sent == [1]
    assert [
        values["status"] for kind, values in cursor.records
        if kind == "auto_reply_status"
    ][-1] == "unknown"


def test_whatsapp_auto_reply_migration_uses_message_and_lead_keys(
    monkeypatch,
):
    from importlib import import_module

    migration = import_module(
        "backend.alembic.versions."
        "20261026_16_whatsapp_common_auto_reply"
    )
    statements = []

    class Operations:
        def execute(self, statement):
            statements.append(str(statement))

    monkeypatch.setattr(migration, "op", Operations())
    migration.upgrade()

    script = "\n".join(statements)
    assert migration.down_revision == "20261026_15"
    assert "whatsapp_processed_messages" in script
    assert "message_id TEXT PRIMARY KEY" in script
    assert "whatsapp_common_auto_replies" in script
    assert "lead_id INTEGER PRIMARY KEY" in script
    assert "inbound_message_id TEXT NOT NULL UNIQUE" in script
    assert "'processing', 'replied', 'failed', 'unknown'" in script
    assert "DROP TABLE" not in script


def test_whatsapp_auto_reply_migration_is_forward_only():
    from importlib import import_module

    migration = import_module(
        "backend.alembic.versions."
        "20261026_16_whatsapp_common_auto_reply"
    )
    with pytest.raises(RuntimeError, match="forward-only"):
        migration.downgrade()


def test_whatsapp_reply_reconciliation_migration_tracks_attempt_evidence(
    monkeypatch,
):
    from importlib import import_module

    migration = import_module(
        "backend.alembic.versions."
        "20261030_21_whatsapp_reply_reconciliation"
    )
    statements = []

    class Operations:
        def execute(self, statement):
            statements.append(str(statement))

    monkeypatch.setattr(migration, "op", Operations())
    migration.upgrade()

    script = "\n".join(statements)
    assert migration.down_revision == "20261029_20"
    assert "sales_person_id INTEGER" in script
    assert "send_tracking_enabled BOOLEAN NOT NULL DEFAULT false" in script
    assert "send_started_at TIMESTAMPTZ" in script


def test_raw_whatsapp_sender_migration_is_forward_only_and_non_destructive(
    monkeypatch,
):
    from importlib import import_module

    migration = import_module(
        "backend.alembic.versions."
        "20261111_32_raw_whatsapp_sender_support"
    )
    statements = []

    class Operations:
        def execute(self, statement):
            statements.append(str(statement))

    monkeypatch.setattr(migration, "op", Operations())
    migration.upgrade()

    script = "\n".join(statements)
    assert migration.revision == "20261111_32"
    assert migration.down_revision == "20261107_31"
    assert "NEW.canonical_phone IS NULL" in script
    assert "NEW.source = 'WhatsApp'" in script
    assert "OLD.canonical_phone IS NULL" in script
    assert "ALTER COLUMN sender_e164 TYPE TEXT" in script
    assert "ADD COLUMN recipient_phone TEXT" in script
    assert "ALTER COLUMN phone_e164 DROP NOT NULL" in script
    assert "public.is_whatsapp_opt_out_message(" in script
    assert "trg_whatsapp_consent_event_validate()" in script
    assert "lead_phone <> NEW.phone_e164" in script
    assert (
        "CREATE OR REPLACE FUNCTION public.link_verified_whatsapp_message"
        in script
    )
    assert "lead_phone IS DISTINCT FROM message_row.sender_e164" in script
    assert "UPDATE public.leads" not in script
    assert "UPDATE public.whatsapp_consent_events" not in script
    assert "DELETE FROM public." not in script
    with pytest.raises(RuntimeError, match="forward-only"):
        migration.downgrade()


def test_raw_phone_identity_lock_also_serializes_canonical_imports():
    locked_values = []

    class LockCursor:
        def execute(self, _query, params):
            locked_values.append(params["canonical_phone"])

    whatsapp_webhook._lock_phone_identity(LockCursor(), "971551373275")

    assert locked_values == ["971551373275", "+971551373275"]


def test_whatsapp_event_timestamp_migration_is_forward_only(monkeypatch):
    from importlib import import_module

    migration = import_module(
        "backend.alembic.versions."
        "20261101_25_whatsapp_event_timestamp_ordering"
    )
    statements = []

    class Operations:
        def execute(self, statement):
            statements.append(str(statement))

    monkeypatch.setattr(migration, "op", Operations())
    migration.upgrade()
    script = "\n".join(statements)

    assert migration.down_revision == "20261101_24"
    assert "ADD COLUMN provider_event_at TIMESTAMPTZ" in script
    assert "ADD COLUMN ingested_at TIMESTAMPTZ" in script
    assert "SET ingested_at = created_at" in script
    assert "ALTER COLUMN ingested_at SET DEFAULT clock_timestamp()" in script
    assert "ALTER COLUMN ingested_at SET NOT NULL" in script
    assert "SET provider_event_at = p_provider_event_at" in script
    assert "DROP TABLE" not in script
    with pytest.raises(RuntimeError, match="forward-only"):
        migration.downgrade()
