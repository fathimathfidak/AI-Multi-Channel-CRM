from contextlib import contextmanager
from datetime import datetime, timezone
from threading import Lock
from concurrent.futures import ThreadPoolExecutor

import pytest

from backend.whatsapp_reply_reconciliation import (
    reconcile_initial_reply,
)


ACCEPTED_AT = datetime(2026, 10, 29, 12, 0, tzinfo=timezone.utc)


class ReconciliationConnection:
    def __init__(
        self,
        *,
        status="unknown",
        sales_person_id=7,
        send_tracking_enabled=True,
        send_started_at=ACCEPTED_AT,
        provider_message_id="wamid.accepted-1",
        accepted_at=ACCEPTED_AT,
        inbound=("919876543210", "919876543210"),
        outbound_exists=False,
    ):
        self.lock = Lock()
        self.claim = (
            "wamid.inbound-1",
            status,
            sales_person_id,
            send_tracking_enabled,
            send_started_at,
            provider_message_id,
            accepted_at,
        )
        self.inbound = inbound
        self.outbound_exists = outbound_exists
        self.inserted_messages = 0

    @contextmanager
    def transaction(self):
        with self.lock:
            yield

    def cursor(self):
        return ReconciliationCursor(self)


class ReconciliationCursor:
    def __init__(self, connection):
        self.connection = connection
        self.result = None

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def execute(self, query, params):
        if "FROM public.whatsapp_common_auto_replies" in query:
            self.result = self.connection.claim
        elif "FROM public.whatsapp_processed_messages AS message" in query:
            self.result = self.connection.inbound
        elif "FROM public.lead_messages" in query:
            self.result = (1,) if self.connection.outbound_exists else None
        elif "INSERT INTO public.lead_messages" in query:
            self.connection.inserted_messages += 1
            self.result = None
        elif "UPDATE public.whatsapp_common_auto_replies" in query:
            if self.connection.claim[1] == "unknown":
                claim = list(self.connection.claim)
                claim[1] = "replied"
                self.connection.claim = tuple(claim)
                self.result = (params[0],)
            else:
                self.result = None
        else:
            raise AssertionError(f"Unexpected SQL: {query}")

    def fetchone(self):
        result, self.result = self.result, None
        return result


def test_complete_acceptance_evidence_reconciles_idempotently():
    connection = ReconciliationConnection()

    assert reconcile_initial_reply(connection, 42) == "reconciled"
    assert reconcile_initial_reply(connection, 42) == "already_reconciled"
    assert connection.claim[1] == "replied"
    assert connection.inserted_messages == 1


@pytest.mark.parametrize(
    "evidence",
    [
        {"provider_message_id": None},
        {"accepted_at": None},
        {"sales_person_id": None},
        {"send_tracking_enabled": False},
        {"send_started_at": None},
    ],
)
def test_incomplete_acceptance_evidence_is_left_unresolved(evidence):
    connection = ReconciliationConnection(**evidence)

    assert (
        reconcile_initial_reply(connection, 42)
        == "incomplete_acceptance_evidence"
    )
    assert connection.claim[1] == "unknown"
    assert connection.inserted_messages == 0


def test_acceptance_timestamp_before_request_start_is_not_reconciled():
    connection = ReconciliationConnection(
        send_started_at=ACCEPTED_AT.replace(hour=13)
    )

    assert (
        reconcile_initial_reply(connection, 42)
        == "incomplete_acceptance_evidence"
    )
    assert connection.claim[1] == "unknown"
    assert connection.inserted_messages == 0


def test_conflicting_inbound_provenance_is_not_reconciled():
    connection = ReconciliationConnection(
        inbound=("919876543210", "919876543211")
    )

    assert (
        reconcile_initial_reply(connection, 42)
        == "conflicting_inbound_evidence"
    )
    assert connection.claim[1] == "unknown"
    assert connection.inserted_messages == 0


def test_existing_outbound_record_is_treated_as_conflicting_evidence():
    connection = ReconciliationConnection(outbound_exists=True)

    assert (
        reconcile_initial_reply(connection, 42)
        == "conflicting_outbound_record"
    )
    assert connection.claim[1] == "unknown"
    assert connection.inserted_messages == 0


def test_reconciliation_is_safe_under_concurrent_attempts():
    connection = ReconciliationConnection()

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(
            lambda _index: reconcile_initial_reply(connection, 42),
            range(2),
        ))

    assert sorted(results) == ["already_reconciled", "reconciled"]
    assert connection.inserted_messages == 1


def test_unattempted_and_uncertain_processing_claims_are_not_retried():
    never_attempted = ReconciliationConnection(
        status="processing",
        send_started_at=None,
        provider_message_id=None,
        accepted_at=None,
    )
    uncertain = ReconciliationConnection(
        status="processing",
        send_started_at=ACCEPTED_AT,
        provider_message_id=None,
        accepted_at=None,
    )

    assert reconcile_initial_reply(never_attempted, 42) == "not_attempted"
    assert reconcile_initial_reply(uncertain, 42) == "outcome_uncertain"
    assert never_attempted.inserted_messages == uncertain.inserted_messages == 0
