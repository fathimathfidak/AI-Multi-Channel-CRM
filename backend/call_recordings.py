"""Authenticated call-session and private recording APIs."""

from datetime import datetime, timedelta, timezone
import hashlib
import logging
import os
from pathlib import Path
import re
import tempfile
from typing import Any
from uuid import uuid4

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Response,
    UploadFile,
    status,
)
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import and_, or_, select, update
from sqlalchemy.exc import IntegrityError

from backend.auth import current_user
from backend.config import (
    call_recordings_max_size_bytes,
    call_recordings_storage_dir,
)
from backend.database import (
    business_manager_assignments_table,
    call_recordings_table,
    call_sessions_table,
    engine,
    leads_table,
)
from backend.lead_details import _require_salesperson_ownership


logger = logging.getLogger(__name__)
router = APIRouter(prefix="/call-recordings", tags=["call-recordings"])

_SESSION_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
_CLIENT_RECORDING_ID_PATTERN = re.compile(r"^[a-f0-9]{64}$")
_STORAGE_KEY_PATTERN = re.compile(
    r"^[a-f0-9]{32}\.(?:mp3|m4a|aac|wav|amr|3gp)$"
)
_SESSION_STATUSES = {"initiated", "ringing", "active", "ended", "unknown"}
_GENERIC_MIME_TYPES = {
    "",
    "application/octet-stream",
    "binary/octet-stream",
}
_FORMAT_INFO = {
    "mp3": (
        "audio/mpeg",
        {"audio/mpeg", "audio/mp3", "audio/x-mpeg"},
    ),
    "m4a": (
        "audio/mp4",
        {"audio/mp4", "audio/m4a", "audio/x-m4a", "application/mp4"},
    ),
    "aac": (
        "audio/aac",
        {"audio/aac", "audio/x-aac", "audio/vnd.dlna.adts"},
    ),
    "wav": (
        "audio/wav",
        {"audio/wav", "audio/x-wav", "audio/wave", "audio/vnd.wave"},
    ),
    "amr": ("audio/amr", {"audio/amr", "audio/3gpp"}),
    "3gp": ("audio/3gpp", {"audio/3gpp", "video/3gpp"}),
}
_CHUNK_SIZE = 1024 * 1024
_TEMP_FILE_AGE = timedelta(days=1)


class CallSessionRegistration(BaseModel):
    lead_id: int = Field(gt=0)
    phone_number: str = Field(min_length=1, max_length=64)
    initiated_at: datetime
    ended_at: datetime | None = None
    session_status: str = Field(pattern=r"^(initiated|ringing|active|ended|unknown)$")
    call_state: str = Field(min_length=1, max_length=20)


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _authorize_lead(connection: Any, lead_id: int, user: dict[str, Any]) -> None:
    lead = connection.execute(
        select(leads_table.c.assigned_to_salesperson_id).where(
            leads_table.c.lead_id == lead_id
        )
    ).first()
    if lead is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Lead not found")

    user_id = int(user["user_id"])
    role_id = int(user["user_type_id"])
    if role_id == 1:
        return
    if role_id == 3:
        _require_salesperson_ownership(connection, lead_id, user_id)
        return
    if role_id == 2:
        salesperson_id = lead[0]
        if salesperson_id is None:
            raise HTTPException(
                status.HTTP_403_FORBIDDEN,
                "Lead is not assigned to this manager's team",
            )
        membership = connection.execute(
            select(business_manager_assignments_table.c.id)
            .where(
                business_manager_assignments_table.c.business_manager_id
                == user_id,
                business_manager_assignments_table.c.sales_person_id
                == salesperson_id,
                business_manager_assignments_table.c.unassigned_at.is_(None),
            )
            .limit(1)
        ).first()
        if membership is not None:
            return
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Lead is not assigned to this manager's team",
        )
    raise HTTPException(
        status.HTTP_403_FORBIDDEN,
        "This account cannot access lead recordings",
    )


def _private_storage_root() -> Path:
    root = call_recordings_storage_dir().resolve()
    repository_root = Path(__file__).resolve().parents[1]
    public_roots = (
        repository_root / "uploads",
        repository_root / "frontend" / "public",
    )
    for public_root in public_roots:
        try:
            root.relative_to(public_root.resolve())
        except ValueError:
            continue
        raise RuntimeError(
            "Call recording storage must be outside public static directories."
        )
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    return root


def _cleanup_stale_upload_temps(root: Path) -> None:
    cutoff = datetime.now(timezone.utc).timestamp() - _TEMP_FILE_AGE.total_seconds()
    try:
        entries = root.iterdir()
        for path in entries:
            if not path.name.startswith(".call-recording-") or not path.name.endswith(
                ".tmp"
            ):
                continue
            try:
                if path.is_file() and path.stat().st_mtime < cutoff:
                    path.unlink()
            except OSError:
                logger.warning("Unable to clean a stale call-recording temp file.")
    except OSError:
        logger.warning("Unable to inspect call-recording temp storage.")


def _sniff_audio(prefix: bytes) -> tuple[str, str] | None:
    if len(prefix) >= 12 and prefix[:4] == b"RIFF" and prefix[8:12] == b"WAVE":
        return "wav", _FORMAT_INFO["wav"][0]
    if prefix.startswith((b"#!AMR\n", b"#!AMR-WB\n")):
        return "amr", _FORMAT_INFO["amr"][0]
    if len(prefix) >= 12 and prefix[4:8] == b"ftyp":
        brand = prefix[8:12].lower()
        if brand.startswith(b"3gp"):
            return "3gp", _FORMAT_INFO["3gp"][0]
        if brand in {b"m4a ", b"m4b ", b"m4p ", b"isom", b"iso2", b"mp41", b"mp42"}:
            return "m4a", _FORMAT_INFO["m4a"][0]
    if len(prefix) >= 2 and prefix[0] == 0xFF and prefix[1] & 0xF6 == 0xF0:
        return "aac", _FORMAT_INFO["aac"][0]
    if prefix.startswith(b"ID3"):
        return "mp3", _FORMAT_INFO["mp3"][0]
    if len(prefix) >= 4:
        header = int.from_bytes(prefix[:4], "big")
        sync = (header >> 21) & 0x7FF
        layer = (header >> 17) & 0x3
        bitrate = (header >> 12) & 0xF
        sample_rate = (header >> 10) & 0x3
        if sync == 0x7FF and layer != 0 and bitrate not in {0, 0xF} and sample_rate != 0x3:
            return "mp3", _FORMAT_INFO["mp3"][0]
    return None


def _validate_declared_mime(content_type: str | None, extension: str) -> None:
    declared = (content_type or "").split(";", 1)[0].strip().lower()
    if declared in _GENERIC_MIME_TYPES:
        return
    if declared not in _FORMAT_INFO[extension][1]:
        raise HTTPException(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            "The declared MIME type does not match the detected audio format.",
        )


def _safe_original_filename(filename: str | None) -> str:
    value = (filename or "recording").replace("\\", "/").split("/")[-1]
    value = "".join(
        character
        for character in value
        if character >= " " and character not in {"\x7f", "\x00"}
    ).strip()
    return value[:255] or "recording"


def _recording_response(row: Any, *, duplicate: bool = False) -> dict[str, Any]:
    result = {
        "recording_id": str(row["recording_id"]),
        "lead_id": int(row["lead_id"]),
        "call_session_id": row["call_session_id"],
        "original_filename": row["original_filename"],
        "mime_type": row["mime_type"],
        "file_size_bytes": int(row["file_size_bytes"]),
        "duration_ms": row["duration_ms"],
        "recorded_at": (
            _utc(row["recorded_at"]).isoformat() if row["recorded_at"] else None
        ),
        "uploaded_at": (
            _utc(row["uploaded_at"]).isoformat() if row["uploaded_at"] else None
        ),
        "upload_status": row["upload_status"],
        "association_status": row["association_status"],
    }
    if duplicate:
        result["duplicate"] = True
    return result


def _existing_duplicate(
    connection: Any,
    *,
    session_id: str,
    client_recording_id: str,
    checksum: str,
) -> Any | None:
    return connection.execute(
        select(call_recordings_table).where(
            or_(
                call_recordings_table.c.file_checksum == checksum,
                and_(
                    call_recordings_table.c.call_session_id == session_id,
                    call_recordings_table.c.client_recording_id
                    == client_recording_id,
                ),
            )
        )
    ).mappings().first()


def _assert_duplicate_matches(
    row: Any,
    *,
    lead_id: int,
    session_id: str,
    checksum: str,
) -> None:
    if (
        int(row["lead_id"]) != lead_id
        or row["call_session_id"] != session_id
        or row["file_checksum"] != checksum
    ):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "This recording identifier or audio checksum is already associated elsewhere.",
        )


def _recording_path(root: Path, storage_key: str) -> Path:
    if not _STORAGE_KEY_PATTERN.fullmatch(storage_key):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Recording not found")
    root = root.resolve()
    path = (root / storage_key).resolve()
    try:
        path.relative_to(root)
    except ValueError as error:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            "Recording not found",
        ) from error
    if not path.is_file():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Recording file is unavailable")
    return path


@router.put("/sessions/{session_id}")
def register_call_session(
    session_id: str,
    payload: CallSessionRegistration,
    user: dict[str, Any] = Depends(current_user),
) -> dict[str, Any]:
    if not _SESSION_ID_PATTERN.fullmatch(session_id):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Invalid call session ID")
    phone = payload.phone_number.strip()
    if not phone or payload.call_state.strip() != payload.call_state:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Invalid call session")
    initiated_at = _utc(payload.initiated_at)
    ended_at = _utc(payload.ended_at) if payload.ended_at is not None else None
    if ended_at is not None and ended_at < initiated_at:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Call session end time precedes its start time",
        )

    with engine.begin() as connection:
        _authorize_lead(connection, payload.lead_id, user)
        existing = connection.execute(
            select(call_sessions_table).where(
                call_sessions_table.c.call_session_id == session_id
            )
        ).mappings().first()
        if existing is not None:
            if (
                int(existing["lead_id"]) != payload.lead_id
                or (
                    int(existing["user_id"]) != int(user["user_id"])
                    and int(user["user_type_id"]) != 1
                )
                or _utc(existing["initiated_at"]) != initiated_at
            ):
                raise HTTPException(
                    status.HTTP_409_CONFLICT,
                    "This call session is already registered to another lead or user.",
                )
            return {
                "call_session_id": session_id,
                "lead_id": payload.lead_id,
                "registered": True,
            }
        connection.execute(
            call_sessions_table.insert().values(
                call_session_id=session_id,
                lead_id=payload.lead_id,
                user_id=int(user["user_id"]),
                phone_number=phone,
                initiated_at=initiated_at,
                ended_at=ended_at,
                session_status=payload.session_status,
                call_state=payload.call_state,
            )
        )
    return {
        "call_session_id": session_id,
        "lead_id": payload.lead_id,
        "registered": True,
    }


@router.post("/upload", status_code=status.HTTP_201_CREATED)
async def upload_call_recording(
    response: Response,
    lead_id: int = Form(gt=0),
    call_session_id: str = Form(min_length=1, max_length=128),
    client_recording_id: str = Form(min_length=64, max_length=64),
    duration_ms: int | None = Form(default=None, ge=0),
    recorded_at: datetime | None = Form(default=None),
    recording: UploadFile = File(...),
    user: dict[str, Any] = Depends(current_user),
) -> dict[str, Any]:
    if not _SESSION_ID_PATTERN.fullmatch(call_session_id):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Invalid call session ID")
    if not _CLIENT_RECORDING_ID_PATTERN.fullmatch(client_recording_id):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Invalid recording identifier",
        )
    if duration_ms is not None and duration_ms > 24 * 60 * 60 * 1000:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Recording duration is invalid",
        )

    root = _private_storage_root()
    _cleanup_stale_upload_temps(root)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=".call-recording-",
        suffix=".tmp",
        dir=root,
    )
    os.close(descriptor)
    temporary_path = Path(temporary_name)
    final_path: Path | None = None
    moved_to_final = False
    committed = False
    size_bytes = 0
    checksum = hashlib.sha256()
    prefix = bytearray()
    maximum_size = call_recordings_max_size_bytes()
    try:
        with temporary_path.open("wb") as target:
            while chunk := await recording.read(_CHUNK_SIZE):
                size_bytes += len(chunk)
                if size_bytes > maximum_size:
                    raise HTTPException(
                        status.HTTP_413_CONTENT_TOO_LARGE,
                        f"Recording exceeds the {maximum_size}-byte upload limit.",
                    )
                if len(prefix) < 64:
                    prefix.extend(chunk[: 64 - len(prefix)])
                checksum.update(chunk)
                target.write(chunk)
            target.flush()
            os.fsync(target.fileno())

        if size_bytes == 0:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                "The uploaded recording is empty.",
            )
        detected = _sniff_audio(bytes(prefix))
        if detected is None:
            raise HTTPException(
                status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                "The uploaded content is not a supported audio format.",
            )
        extension, detected_mime = detected
        _validate_declared_mime(recording.content_type, extension)
        file_checksum = checksum.hexdigest()
        original_filename = _safe_original_filename(recording.filename)
        recorded_at_utc = _utc(recorded_at) if recorded_at is not None else None
        storage_key = f"{uuid4().hex}.{extension}"
        final_path = root / storage_key
        if final_path.exists():
            raise HTTPException(
                status.HTTP_500_INTERNAL_SERVER_ERROR,
                "Could not allocate private recording storage.",
            )

        duplicate_response: dict[str, Any] | None = None
        with engine.begin() as connection:
            _authorize_lead(connection, lead_id, user)
            session = connection.execute(
                select(call_sessions_table).where(
                    call_sessions_table.c.call_session_id == call_session_id,
                    call_sessions_table.c.lead_id == lead_id,
                )
            ).mappings().first()
            if session is None:
                raise HTTPException(
                    status.HTTP_422_UNPROCESSABLE_CONTENT,
                    "Call session does not belong to this lead.",
                )
            if (
                int(session["user_id"]) != int(user["user_id"])
                and int(user["user_type_id"]) != 1
            ):
                raise HTTPException(
                    status.HTTP_403_FORBIDDEN,
                    "Call session belongs to another user.",
                )

            existing = _existing_duplicate(
                connection,
                session_id=call_session_id,
                client_recording_id=client_recording_id,
                checksum=file_checksum,
            )
            if existing is not None:
                _assert_duplicate_matches(
                    existing,
                    lead_id=lead_id,
                    session_id=call_session_id,
                    checksum=file_checksum,
                )
                duplicate_response = {
                    "recording": _recording_response(existing, duplicate=True),
                    "duplicate": True,
                }
            else:
                os.replace(temporary_path, final_path)
                moved_to_final = True
                recording_id = str(uuid4())
                connection.execute(
                    call_recordings_table.insert().values(
                        recording_id=recording_id,
                        lead_id=lead_id,
                        call_session_id=call_session_id,
                        uploaded_by_user_id=int(user["user_id"]),
                        client_recording_id=client_recording_id,
                        original_filename=original_filename,
                        storage_key=storage_key,
                        mime_type=detected_mime,
                        file_size_bytes=size_bytes,
                        duration_ms=duration_ms,
                        recorded_at=recorded_at_utc,
                        file_checksum=file_checksum,
                        upload_status="uploaded",
                        association_status="matched",
                    )
                )
                stored = connection.execute(
                    select(call_recordings_table).where(
                        call_recordings_table.c.recording_id == recording_id
                    )
                ).mappings().one()
                duplicate_response = {
                    "recording": _recording_response(stored),
                    "duplicate": False,
                }

        assert duplicate_response is not None
        committed = moved_to_final
        if duplicate_response["duplicate"]:
            response.status_code = status.HTTP_200_OK
        return duplicate_response
    except IntegrityError:
        if moved_to_final and final_path is not None:
            final_path.unlink(missing_ok=True)
            moved_to_final = False
        with engine.connect() as connection:
            existing = _existing_duplicate(
                connection,
                session_id=call_session_id,
                client_recording_id=client_recording_id,
                checksum=checksum.hexdigest(),
            )
        if existing is None:
            logger.exception("Call recording database insert failed.")
            raise HTTPException(
                status.HTTP_500_INTERNAL_SERVER_ERROR,
                "The recording could not be stored.",
            )
        _assert_duplicate_matches(
            existing,
            lead_id=lead_id,
            session_id=call_session_id,
            checksum=checksum.hexdigest(),
        )
        return {
            "recording": _recording_response(existing, duplicate=True),
            "duplicate": True,
        }
    except HTTPException:
        raise
    except Exception as error:
        logger.exception("Call recording upload failed.")
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "The recording could not be stored.",
        ) from error
    finally:
        try:
            temporary_path.unlink(missing_ok=True)
        except OSError:
            logger.warning("Unable to remove a temporary call recording.")
        if moved_to_final and not committed and final_path is not None:
            try:
                final_path.unlink(missing_ok=True)
            except OSError:
                logger.warning("Unable to remove an orphaned call recording.")
        await recording.close()


@router.get("/leads/{lead_id}")
def list_lead_recordings(
    lead_id: int,
    user: dict[str, Any] = Depends(current_user),
) -> dict[str, Any]:
    with engine.connect() as connection:
        _authorize_lead(connection, lead_id, user)
        rows = connection.execute(
            select(call_recordings_table)
            .where(call_recordings_table.c.lead_id == lead_id)
            .order_by(
                call_recordings_table.c.recorded_at.desc().nullslast(),
                call_recordings_table.c.uploaded_at.desc(),
            )
        ).mappings().all()
    return {"recordings": [_recording_response(row) for row in rows]}


def _authorized_recording(
    recording_id: str,
    user: dict[str, Any],
) -> Any:
    with engine.connect() as connection:
        row = connection.execute(
            select(call_recordings_table).where(
                call_recordings_table.c.recording_id == recording_id
            )
        ).mappings().first()
        if row is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Recording not found")
        _authorize_lead(connection, int(row["lead_id"]), user)
        return dict(row)


@router.get("/{recording_id}")
def get_recording_metadata(
    recording_id: str,
    user: dict[str, Any] = Depends(current_user),
) -> dict[str, Any]:
    row = _authorized_recording(recording_id, user)
    return {"recording": _recording_response(row)}


def _recording_file_response(
    recording_id: str,
    user: dict[str, Any],
    *,
    disposition: str,
) -> FileResponse:
    row = _authorized_recording(recording_id, user)
    try:
        path = _recording_path(_private_storage_root(), row["storage_key"])
    except HTTPException:
        with engine.begin() as connection:
            connection.execute(
                update(call_recordings_table)
                .where(call_recordings_table.c.recording_id == recording_id)
                .values(upload_status="missing")
            )
        raise
    filename = _safe_original_filename(row["original_filename"])
    return FileResponse(
        path,
        media_type=row["mime_type"],
        filename=filename,
        content_disposition_type=disposition,
        headers={
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/{recording_id}/stream")
def stream_recording(
    recording_id: str,
    user: dict[str, Any] = Depends(current_user),
) -> FileResponse:
    return _recording_file_response(recording_id, user, disposition="inline")


@router.get("/{recording_id}/download")
def download_recording(
    recording_id: str,
    user: dict[str, Any] = Depends(current_user),
) -> FileResponse:
    return _recording_file_response(recording_id, user, disposition="attachment")
