"""Safely reconcile confirmed initial WhatsApp replies without sending."""

import argparse
from typing import Any


def reconcile_initial_reply(connection: Any, lead_id: int) -> str:
    """Link only a confirmed provider acceptance to the CRM message history."""
    from backend.whatsapp_webhook import (
        COMMON_AUTOMATIC_REPLY,
        OUTGOING_MESSAGE_MARKER,
    )

    with connection.transaction():
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT inbound_message_id, status, sales_person_id,
                       send_tracking_enabled, send_started_at,
                       provider_message_id, accepted_at
                FROM public.whatsapp_common_auto_replies
                WHERE lead_id = %s
                FOR UPDATE
                """,
                (lead_id,),
            )
            claim = cursor.fetchone()
            if claim is None:
                return "not_found"

            (
                inbound_message_id,
                status,
                sales_person_id,
                send_tracking_enabled,
                send_started_at,
                provider_message_id,
                accepted_at,
            ) = claim

            if status == "replied":
                return "already_reconciled"
            if status == "processing":
                if send_tracking_enabled and send_started_at is None:
                    return "not_attempted"
                return "outcome_uncertain"
            if status != "unknown":
                return "not_reconcilable"
            if (
                provider_message_id is None
                or accepted_at is None
                or sales_person_id is None
                or send_started_at is None
                or accepted_at < send_started_at
                or not send_tracking_enabled
            ):
                return "incomplete_acceptance_evidence"

            cursor.execute(
                """
                SELECT message.sender_e164,
                       regexp_replace(lead.canonical_phone, '^\\+', '')
                FROM public.whatsapp_processed_messages AS message
                JOIN public.leads AS lead
                    ON lead.lead_id = message.lead_id
                WHERE message.message_id = %s
                  AND message.lead_id = %s
                  AND message.direction = 'inbound'
                  AND message.signature_verified IS TRUE
                """,
                (inbound_message_id, lead_id),
            )
            inbound = cursor.fetchone()
            if inbound is None or inbound[0] != inbound[1]:
                return "conflicting_inbound_evidence"

            message_datetime = accepted_at.replace(tzinfo=None)
            cursor.execute(
                """
                SELECT 1
                FROM public.lead_messages
                WHERE message_lead_id = %s
                  AND message_sales_person_id = %s
                  AND message_datetime = %s
                  AND messages = %s
                LIMIT 1
                """,
                (
                    lead_id,
                    sales_person_id,
                    message_datetime,
                    f"{OUTGOING_MESSAGE_MARKER}{COMMON_AUTOMATIC_REPLY}",
                ),
            )
            if cursor.fetchone() is not None:
                return "conflicting_outbound_record"

            cursor.execute(
                """
                INSERT INTO public.lead_messages
                    (messages, message_datetime, message_lead_id,
                     message_sales_person_id)
                VALUES (%s, %s, %s, %s)
                """,
                (
                    f"{OUTGOING_MESSAGE_MARKER}{COMMON_AUTOMATIC_REPLY}",
                    message_datetime,
                    lead_id,
                    sales_person_id,
                ),
            )
            cursor.execute(
                """
                UPDATE public.whatsapp_common_auto_replies
                SET status = 'replied', updated_at = CURRENT_TIMESTAMP
                WHERE lead_id = %s
                  AND status = 'unknown'
                  AND provider_message_id = %s
                  AND accepted_at = %s
                RETURNING lead_id
                """,
                (lead_id, provider_message_id, accepted_at),
            )
            if cursor.fetchone() is None:
                raise RuntimeError(
                    "Initial reply changed during reconciliation"
                )
    return "reconciled"


def main() -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Reconcile a confirmed WhatsApp initial reply without sending."
        )
    )
    parser.add_argument("--lead-id", type=int, required=True)
    parser.add_argument(
        "--confirm",
        action="store_true",
        help="confirm that the configured database is the intended target",
    )
    args = parser.parse_args()
    if args.lead_id <= 0:
        parser.error("--lead-id must be positive")
    if not args.confirm:
        parser.error(
            "refusing to connect without --confirm; verify the database target"
        )

    from backend.whatsapp_webhook import _database_connection

    with _database_connection() as connection:
        result = reconcile_initial_reply(connection, args.lead_id)
    print(result)


if __name__ == "__main__":
    main()
