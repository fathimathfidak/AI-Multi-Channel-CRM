from types import SimpleNamespace

from backend.date_time import opt_in_utc_timestamp_metadata


class RecordingConnection:
    def __init__(self):
        self.statements = []
        self.dialect = SimpleNamespace(name="postgresql")

    def execute(self, statement):
        self.statements.append(str(statement))


def test_timestamp_opt_in_is_transaction_local():
    connection = RecordingConnection()

    opt_in_utc_timestamp_metadata(connection)

    assert connection.statements == [
        "SET LOCAL crm.timestamp_convention = 'utc-v1'",
        (
            "SELECT set_config("
            "'crm.timestamp_transaction_id', txid_current()::text, TRUE)"
        ),
    ]
