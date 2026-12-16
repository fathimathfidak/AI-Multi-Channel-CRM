from datetime import datetime, timezone
import io
import wave

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.pool import StaticPool

from backend import call_recordings
from backend.auth import current_user
from backend.database import call_recordings_table, call_sessions_table
from backend.main import app


SALES_PERSON = {
    "user_id": 5,
    "user_type_id": 3,
    "status": 1,
}
OTHER_SALES_PERSON = {
    "user_id": 6,
    "user_type_id": 3,
    "status": 1,
}
ADMIN = {
    "user_id": 1,
    "user_type_id": 1,
    "status": 1,
}
SESSION_ID = "a" * 32
RECORDING_ID = "b" * 64
INITIATED_AT = datetime(2026, 12, 14, 7, 0, tzinfo=timezone.utc)


def _sample_wav() -> bytes:
    output = io.BytesIO()
    with wave.open(output, "wb") as audio:
        audio.setparams((1, 2, 8000, 400, "NONE", "not compressed"))
        audio.writeframes(bytes(800))
    return output.getvalue()


WAV_BYTES = _sample_wav()


@pytest.fixture
def api(monkeypatch, tmp_path):
    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    with test_engine.begin() as connection:
        connection.execute(
            text(
                """
                CREATE TABLE users (user_id INTEGER PRIMARY KEY)
                """
            )
        )
        connection.execute(
            text(
                """
                CREATE TABLE leads (
                    lead_id INTEGER PRIMARY KEY,
                    assigned_to_salesperson_id INTEGER
                )
                """
            )
        )
        connection.execute(
            text(
                """
                CREATE TABLE lead_assignments (
                    id INTEGER PRIMARY KEY,
                    lead_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    unassigned_at TIMESTAMP
                )
                """
            )
        )
        connection.execute(
            text(
                """
                CREATE TABLE business_manager_assignments (
                    id INTEGER PRIMARY KEY,
                    business_manager_id INTEGER NOT NULL,
                    sales_person_id INTEGER NOT NULL,
                    unassigned_at TIMESTAMP
                )
                """
            )
        )
        connection.execute(
            text(
                """
                INSERT INTO users (user_id) VALUES (1), (5), (6)
                """
            )
        )
        connection.execute(
            text(
                """
                INSERT INTO leads (lead_id, assigned_to_salesperson_id)
                VALUES (10, 5), (11, 6)
                """
            )
        )
        connection.execute(
            text(
                """
                INSERT INTO lead_assignments (id, lead_id, user_id)
                VALUES (1, 10, 5), (2, 11, 6)
                """
            )
        )
        call_sessions_table.create(connection)
        call_recordings_table.create(connection)

    monkeypatch.setattr(call_recordings, "engine", test_engine)
    monkeypatch.setattr(
        call_recordings,
        "call_recordings_storage_dir",
        lambda: tmp_path / "private-recordings",
    )
    monkeypatch.setattr(
        call_recordings,
        "call_recordings_max_size_bytes",
        lambda: 1024,
    )
    previous_overrides = app.dependency_overrides.copy()
    app.dependency_overrides[current_user] = lambda: SALES_PERSON
    with TestClient(app) as client:
        yield client, test_engine
    app.dependency_overrides.clear()
    app.dependency_overrides.update(previous_overrides)
    test_engine.dispose()


def _session_payload(lead_id=10):
    return {
        "lead_id": lead_id,
        "phone_number": "+1 202 555 0142",
        "initiated_at": INITIATED_AT.isoformat(),
        "ended_at": datetime(2026, 12, 14, 7, 2, tzinfo=timezone.utc).isoformat(),
        "session_status": "ended",
        "call_state": "idle",
    }


def _register_session(client, session_id=SESSION_ID, lead_id=10):
    return client.put(
        f"/call-recordings/sessions/{session_id}",
        json=_session_payload(lead_id),
    )


def _upload(client, *, lead_id=10, session_id=SESSION_ID, file=WAV_BYTES):
    return client.post(
        "/call-recordings/upload",
        data={
            "lead_id": str(lead_id),
            "call_session_id": session_id,
            "client_recording_id": RECORDING_ID,
            "duration_ms": "12000",
            "recorded_at": INITIATED_AT.isoformat(),
        },
        files={"recording": ("call.wav", file, "audio/wav")},
    )


def test_authenticated_upload_stores_file_privately_and_returns_metadata(api):
    client, _ = api
    assert _register_session(client).status_code == 200

    response = _upload(client)

    assert response.status_code == 201
    body = response.json()
    assert body["duplicate"] is False
    recording = body["recording"]
    assert recording["lead_id"] == 10
    assert recording["call_session_id"] == SESSION_ID
    assert recording["mime_type"] == "audio/wav"
    assert recording["file_size_bytes"] == len(WAV_BYTES)
    assert recording["upload_status"] == "uploaded"
    storage_dir = call_recordings.call_recordings_storage_dir()
    stored = list(storage_dir.iterdir())
    assert len(stored) == 1
    assert stored[0].read_bytes() == WAV_BYTES
    assert "private-recordings" not in response.text


@pytest.mark.parametrize(
    ("name", "payload", "mime_type", "expected_status"),
    [
        ("bad.bin", b"not audio content", "application/octet-stream", 415),
        ("call.wav", WAV_BYTES, "audio/mpeg", 415),
        ("empty.wav", b"", "audio/wav", 400),
        ("too-large.wav", WAV_BYTES + b"\x00" * 1100, "audio/wav", 413),
    ],
)
def test_upload_rejects_invalid_or_oversized_content(
    api,
    name,
    payload,
    mime_type,
    expected_status,
):
    client, _ = api
    assert _register_session(client).status_code == 200
    response = client.post(
        "/call-recordings/upload",
        data={
            "lead_id": "10",
            "call_session_id": SESSION_ID,
            "client_recording_id": RECORDING_ID,
        },
        files={"recording": (name, payload, mime_type)},
    )

    assert response.status_code == expected_status


def test_salesperson_cannot_upload_or_retrieve_an_unassigned_lead(api):
    client, _ = api
    previous = app.dependency_overrides[current_user]
    app.dependency_overrides[current_user] = lambda: OTHER_SALES_PERSON
    try:
        response = _register_session(client, session_id="c" * 32, lead_id=10)
        assert response.status_code == 403
        assert client.get("/call-recordings/leads/10").status_code == 403
    finally:
        app.dependency_overrides[current_user] = previous


def test_upload_requires_existing_session_for_the_same_lead(api):
    client, _ = api
    previous = app.dependency_overrides[current_user]
    app.dependency_overrides[current_user] = lambda: ADMIN
    try:
        assert _register_session(
            client,
            session_id="c" * 32,
            lead_id=11,
        ).status_code == 200
    finally:
        app.dependency_overrides[current_user] = previous

    response = _upload(client, session_id="c" * 32)

    assert response.status_code == 422
    assert "does not belong" in response.json()["detail"]


def test_upload_is_idempotent_by_client_id_and_checksum(api):
    client, _ = api
    assert _register_session(client).status_code == 200
    first = _upload(client)
    second = _upload(client)

    assert first.status_code == 201
    assert second.status_code == 200
    assert second.json()["duplicate"] is True
    assert (
        first.json()["recording"]["recording_id"]
        == second.json()["recording"]["recording_id"]
    )
    assert len(list(call_recordings.call_recordings_storage_dir().iterdir())) == 1


def test_lead_recording_list_and_authenticated_stream_and_download(api):
    client, _ = api
    assert _register_session(client).status_code == 200
    uploaded = _upload(client).json()["recording"]
    recording_id = uploaded["recording_id"]

    listed = client.get("/call-recordings/leads/10")
    streamed = client.get(f"/call-recordings/{recording_id}/stream")
    ranged = client.get(
        f"/call-recordings/{recording_id}/stream",
        headers={"Range": "bytes=0-9"},
    )
    downloaded = client.get(f"/call-recordings/{recording_id}/download")
    details = client.get(f"/call-recordings/{recording_id}")

    assert listed.status_code == 200
    assert listed.json()["recordings"][0]["recording_id"] == recording_id
    assert listed.json()["recordings"][0]["recorded_at"].endswith("+00:00")
    assert listed.json()["recordings"][0]["uploaded_at"].endswith("+00:00")
    assert details.status_code == 200
    assert streamed.status_code == 200
    assert streamed.content == WAV_BYTES
    assert streamed.headers["content-type"] == "audio/wav"
    assert "inline" in streamed.headers["content-disposition"]
    with wave.open(io.BytesIO(streamed.content), "rb") as audio:
        assert audio.getnchannels() == 1
        assert audio.getframerate() == 8000
        assert audio.getnframes() == 400
    assert ranged.status_code == 206
    assert ranged.content == WAV_BYTES[:10]
    assert downloaded.status_code == 200
    assert downloaded.content == WAV_BYTES
    assert "attachment" in downloaded.headers["content-disposition"]
    assert streamed.headers["cache-control"] == "private, no-store"


def test_unassigned_salesperson_cannot_stream_or_download(api):
    client, _ = api
    assert _register_session(client).status_code == 200
    recording_id = _upload(client).json()["recording"]["recording_id"]
    previous = app.dependency_overrides[current_user]
    app.dependency_overrides[current_user] = lambda: OTHER_SALES_PERSON
    try:
        streamed = client.get(f"/call-recordings/{recording_id}/stream")
        downloaded = client.get(f"/call-recordings/{recording_id}/download")
    finally:
        app.dependency_overrides[current_user] = previous

    assert streamed.status_code == 403
    assert downloaded.status_code == 403


def test_missing_stored_file_is_reported_without_exposing_path(api):
    client, test_engine = api
    assert _register_session(client).status_code == 200
    recording_id = _upload(client).json()["recording"]["recording_id"]
    with test_engine.connect() as connection:
        row = connection.execute(
            text(
                "SELECT storage_key FROM call_recordings WHERE recording_id = :id"
            ),
            {"id": recording_id},
        ).one()
    (call_recordings.call_recordings_storage_dir() / row[0]).unlink()

    response = client.get(f"/call-recordings/{recording_id}/stream")
    listing = client.get("/call-recordings/leads/10")

    assert response.status_code == 404
    assert "Recording file is unavailable" in response.json()["detail"]
    assert listing.json()["recordings"][0]["upload_status"] == "missing"
    assert str(call_recordings.call_recordings_storage_dir()) not in response.text


def test_missing_authentication_is_rejected(api):
    client, _ = api
    previous = app.dependency_overrides.pop(current_user)
    try:
        response = client.get("/call-recordings/leads/10")
        assert response.status_code == 401
    finally:
        app.dependency_overrides[current_user] = previous


def test_call_session_id_cannot_be_reassigned_to_another_lead(api):
    client, _ = api
    assert _register_session(client).status_code == 200
    conflict = client.put(
        f"/call-recordings/sessions/{SESSION_ID}",
        json=_session_payload(lead_id=11),
    )

    assert conflict.status_code in {403, 409}


def test_duplicate_checksum_cannot_be_reused_for_another_session(api):
    client, _ = api
    assert _register_session(client).status_code == 200
    first = _upload(client)
    second_session = "c" * 32
    assert _register_session(client, session_id=second_session).status_code == 200
    duplicate = _upload(
        client,
        session_id=second_session,
        file=WAV_BYTES,
    )

    assert first.status_code == 201
    assert duplicate.status_code == 409


@pytest.mark.parametrize(
    ("prefix", "extension"),
    [
        (b"ID3\x04\x00\x00", "mp3"),
        (b"\x00\x00\x00\x18ftypM4A ", "m4a"),
        (b"\xff\xf1\x50\x80", "aac"),
        (b"#!AMR\n", "amr"),
        (b"\x00\x00\x00\x18ftyp3gp6", "3gp"),
        (b"RIFF\x24\x00\x00\x00WAVE", "wav"),
    ],
)
def test_audio_signature_detection_uses_content_not_filename(prefix, extension):
    assert call_recordings._sniff_audio(prefix) == (
        extension,
        call_recordings._FORMAT_INFO[extension][0],
    )


def test_storage_configuration_cannot_point_to_public_uploads(monkeypatch):
    public_root = call_recordings.Path(__file__).resolve().parents[0] / "uploads"
    monkeypatch.setattr(
        call_recordings,
        "call_recordings_storage_dir",
        lambda: public_root / "products",
    )

    with pytest.raises(RuntimeError, match="public static"):
        call_recordings._private_storage_root()
