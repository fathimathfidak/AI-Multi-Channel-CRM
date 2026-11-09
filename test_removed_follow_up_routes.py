from fastapi.testclient import TestClient

import backend.main as main


def test_manual_follow_up_routes_are_removed():
    client = TestClient(main.app)
    paths = (
        "/business-manager/follow-ups",
        "/business-manager/follow-ups/options",
        "/sales-person/follow-ups",
        "/sales-person/follow-ups/1",
    )

    for path in paths:
        assert client.get(path).status_code == 404


def test_existing_follow_up_tables_remain_described_for_history_and_job():
    from backend.database import follow_ups_table, notification_table

    assert follow_ups_table.name == "follow_ups"
    assert notification_table.c.follow_up_id.nullable is True
