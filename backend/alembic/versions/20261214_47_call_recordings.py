"""Add server-side call sessions and private call recordings."""

from alembic import op


revision = "20261214_47_call_recordings"
down_revision = "20261203_46_ai_lead_scoring"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE public.call_sessions (
            call_session_id VARCHAR(128) PRIMARY KEY,
            lead_id INTEGER NOT NULL
                REFERENCES public.leads(lead_id) ON DELETE CASCADE,
            user_id INTEGER NOT NULL
                REFERENCES public.users(user_id) ON DELETE RESTRICT,
            phone_number VARCHAR(64) NOT NULL,
            initiated_at TIMESTAMPTZ NOT NULL,
            ended_at TIMESTAMPTZ,
            session_status VARCHAR(20) NOT NULL
                CHECK (session_status IN (
                    'initiated', 'ringing', 'active', 'ended', 'unknown'
                )),
            call_state VARCHAR(20) NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
            CONSTRAINT uq_call_sessions_session_lead
                UNIQUE (call_session_id, lead_id)
        )
        """
    )
    op.execute(
        """
        CREATE INDEX ix_call_sessions_lead_initiated
            ON public.call_sessions (lead_id, initiated_at DESC)
        """
    )
    op.execute(
        """
        CREATE TABLE public.call_recordings (
            recording_id VARCHAR(36) PRIMARY KEY,
            lead_id INTEGER NOT NULL,
            call_session_id VARCHAR(128) NOT NULL,
            uploaded_by_user_id INTEGER NOT NULL
                REFERENCES public.users(user_id) ON DELETE RESTRICT,
            client_recording_id VARCHAR(64) NOT NULL,
            original_filename VARCHAR(255) NOT NULL,
            storage_key VARCHAR(128) NOT NULL UNIQUE,
            mime_type VARCHAR(100) NOT NULL,
            file_size_bytes BIGINT NOT NULL CHECK (file_size_bytes > 0),
            duration_ms BIGINT CHECK (duration_ms IS NULL OR duration_ms >= 0),
            recorded_at TIMESTAMPTZ,
            uploaded_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
            file_checksum VARCHAR(64) NOT NULL UNIQUE,
            upload_status VARCHAR(20) NOT NULL
                CHECK (upload_status IN ('uploaded', 'missing')),
            association_status VARCHAR(30) NOT NULL
                CHECK (association_status IN (
                    'matched', 'pending_confirmation'
                )),
            CONSTRAINT fk_call_recordings_session_lead
                FOREIGN KEY (call_session_id, lead_id)
                REFERENCES public.call_sessions(call_session_id, lead_id)
                ON DELETE CASCADE,
            CONSTRAINT uq_call_recordings_session_client_id
                UNIQUE (call_session_id, client_recording_id)
        )
        """
    )
    op.execute(
        """
        CREATE INDEX ix_call_recordings_lead_recorded
            ON public.call_recordings (lead_id, recorded_at DESC)
        """
    )
    op.execute(
        """
        CREATE INDEX ix_call_recordings_session
            ON public.call_recordings (call_session_id)
        """
    )


def downgrade() -> None:
    raise RuntimeError(
        "Call recording storage is forward-only to avoid orphaning or "
        "deleting uploaded audio."
    )
