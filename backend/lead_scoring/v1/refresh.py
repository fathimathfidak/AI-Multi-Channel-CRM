"""Daily lead scoring refresh and queued-event reconciliation entry point."""

from backend.lead_scoring.v1.service import refresh_daily


def main() -> None:
    pending_count, refreshed_count = refresh_daily()
    print(
        "Lead scoring refresh completed: "
        f"pending_events={pending_count}, daily_snapshots={refreshed_count}"
    )


if __name__ == "__main__":
    main()
