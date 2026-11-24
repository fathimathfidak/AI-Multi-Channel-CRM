from fastapi import HTTPException
import pytest

import backend.whatsapp_embedded_signup as signup


ADMIN = {
    "user_id": 1,
    "user_type_id": 1,
    "status": 1,
}

SESSION_INFO = {
    "type": "WA_EMBEDDED_SIGNUP",
    "event": "FINISH_WHATSAPP_BUSINESS_APP_ONBOARDING",
    "data": {
        "phone_number_id": "123456789",
        "messaging_account_ids": ["987654321"],
        "business_id": "1122334455",
        "is_on_biz_app": True,
    },
}


def test_signup_completion_rejects_non_coexistence_session():
    session_info = {
        **SESSION_INFO,
        "event": "FINISH",
    }

    with pytest.raises(HTTPException) as error:
        signup._validate_session_info(session_info)

    assert error.value.status_code == 422


def test_signup_completion_requires_business_app_flag():
    session_info = {
        **SESSION_INFO,
        "data": {**SESSION_INFO["data"], "is_on_biz_app": False},
    }

    with pytest.raises(HTTPException) as error:
        signup._validate_session_info(session_info)

    assert error.value.status_code == 422


def test_meta_verification_rejects_number_mismatch(monkeypatch):
    class Response:
        ok = True

        def __init__(self, value):
            self.value = value

        def json(self):
            return self.value

    responses = iter([
        Response({
            "display_phone_number": "+14155552671",
            "is_on_biz_app": True,
            "platform_type": "CLOUD_API",
        }),
        Response({"data": [{"id": "123456789"}]}),
    ])
    monkeypatch.setattr(
        signup,
        "whatsapp_embedded_signup_graph_api_version",
        lambda: "v27.0",
    )
    monkeypatch.setattr(
        signup,
        "whatsapp_expected_coexistence_phone",
        lambda: "+919995715997",
    )
    monkeypatch.setattr(
        signup.requests,
        "get",
        lambda *_args, **_kwargs: next(responses),
    )

    with pytest.raises(HTTPException) as error:
        signup._verify_coexistence_number(
            access_token="synthetic-meta-access-token",
            phone_number_id="123456789",
            messaging_account_id="987654321",
        )

    assert error.value.status_code == 409


def test_signup_completion_is_disabled_without_explicit_enablement(monkeypatch):
    monkeypatch.setattr(signup, "_feature_ready", lambda: False)

    with pytest.raises(HTTPException) as error:
        signup.complete_embedded_signup(
            signup.EmbeddedSignupCompletion(
                code="temporary-code",
                session_info=SESSION_INFO,
            ),
            ADMIN,
        )

    assert error.value.status_code == 503


def test_signup_readiness_fails_closed_for_invalid_encryption_key(monkeypatch):
    monkeypatch.setenv("WHATSAPP_EMBEDDED_SIGNUP_ENABLED", "true")
    monkeypatch.setenv("META_APP_ID", "test-app-id")
    monkeypatch.setenv("META_APP_SECRET", "test-app-secret")
    monkeypatch.setenv("WHATSAPP_EMBEDDED_SIGNUP_CONFIG_ID", "test-config-id")
    monkeypatch.setenv(
        "WHATSAPP_COEXISTENCE_EXPECTED_PHONE",
        "+919995715997",
    )
    monkeypatch.setenv("WHATSAPP_TOKEN_ENCRYPTION_KEY", "not-a-fernet-key")

    assert signup._feature_ready() is False


def test_signup_completion_stores_token_without_returning_it(monkeypatch):
    access_token = "synthetic-meta-access-token"
    subscribed_accounts = []
    monkeypatch.setattr(signup, "_feature_ready", lambda: True)
    monkeypatch.setattr(
        signup,
        "_exchange_signup_code",
        lambda _code: access_token,
    )
    monkeypatch.setattr(
        signup,
        "_verify_coexistence_number",
        lambda **_kwargs: "+919995715997",
    )
    monkeypatch.setattr(
        signup,
        "register_connection",
        lambda **kwargs: {
            "connection_id": 42,
            "display_phone_number": kwargs["display_phone_number"],
            "phone_number_id": kwargs["phone_number_id"],
            "whatsapp_business_account_id":
                kwargs["whatsapp_business_account_id"],
            "connection_type": kwargs["connection_type"],
            "status": kwargs["connection_status"],
            "coexistence_enabled": kwargs["coexistence_enabled"],
        },
    )
    monkeypatch.setattr(
        signup,
        "_subscribe_app",
        lambda account_id, _token: subscribed_accounts.append(account_id),
    )
    monkeypatch.setattr(
        signup,
        "activate_coexistence_connection",
        lambda _connection_id: None,
    )

    result = signup.complete_embedded_signup(
        signup.EmbeddedSignupCompletion(
            code="temporary-code",
            session_info=SESSION_INFO,
        ),
        ADMIN,
    )

    assert result["connection"]["status"] == "active"
    assert result["connection"]["coexistence_enabled"] is True
    assert subscribed_accounts == ["987654321"]
    assert access_token not in str(result)


def test_coexistence_audit_stores_only_metadata_and_fingerprint(monkeypatch):
    recorded = []

    class Result:
        @staticmethod
        def first():
            return {"event_id": 1}

    class Connection:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def execute(self, _statement, parameters):
            recorded.append(parameters)
            return Result()

    class Engine:
        @staticmethod
        def begin():
            return Connection()

    monkeypatch.setattr(signup, "engine", Engine())
    monkeypatch.setattr(
        signup,
        "connection_for_phone_number_id",
        lambda _phone_number_id: {
            "connection_id": 42,
        },
    )
    payload = {
        "entry": [{
            "id": "987654321",
            "changes": [{
                "field": "history",
                "value": {
                    "metadata": {"phone_number_id": "123456789"},
                    "messages": [{"text": {"body": "private history body"}}],
                    "contacts": [{"profile": {"name": "Private Name"}}],
                },
            }],
        }],
    }

    assert signup.audit_coexistence_webhooks(payload) == 1
    assert len(recorded) == 1
    assert recorded[0]["connection_id"] == 42
    assert recorded[0]["fingerprint"]
    assert "private history body" not in str(recorded[0])
    assert "Private Name" not in str(recorded[0])


def test_coexistence_sync_rejects_when_sync_flag_is_disabled_without_side_effects(
    monkeypatch,
):
    calls = []

    class SideEffectGuard:
        def connect(self):
            calls.append("database")
            pytest.fail("database must not be accessed when sync is disabled")

        def begin(self):
            calls.append("database")
            pytest.fail("database must not be accessed when sync is disabled")

    monkeypatch.setenv("WHATSAPP_EMBEDDED_SIGNUP_ENABLED", "true")
    monkeypatch.setenv("WHATSAPP_COEXISTENCE_SYNC_ENABLED", "false")
    monkeypatch.setattr(signup, "engine", SideEffectGuard())
    monkeypatch.setattr(
        signup,
        "_require_enabled",
        lambda: pytest.fail("signup readiness must not run before sync gate"),
    )
    monkeypatch.setattr(
        signup,
        "connection_access_token",
        lambda *_args, **_kwargs: pytest.fail(
            "connection token must not be read when sync is disabled"
        ),
    )
    monkeypatch.setattr(
        signup,
        "_request_one_time_sync",
        lambda **_kwargs: pytest.fail(
            "sync request must not be dispatched when disabled"
        ),
    )
    monkeypatch.setattr(
        signup.requests,
        "post",
        lambda *_args, **_kwargs: pytest.fail(
            "Meta must not be called when sync is disabled"
        ),
    )

    with pytest.raises(HTTPException) as error:
        signup.start_coexistence_sync(
            2,
            signup.CoexistenceSyncConfirmation(
                confirm_history_and_contacts=True,
            ),
            ADMIN,
        )

    assert error.value.status_code == 503
    assert error.value.detail == "WhatsApp coexistence sync is disabled"
    assert calls == []


def test_coexistence_sync_dispatch_requires_explicit_sync_flag(monkeypatch):
    dispatched = []

    class Result:
        def mappings(self):
            return self

        @staticmethod
        def first():
            return {
                "phone_number_id": "1058623910662087",
                "connection_type": "coexistence",
                "coexistence_enabled": True,
            }

    class Connection:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        @staticmethod
        def execute(*_args, **_kwargs):
            return Result()

    class Engine:
        @staticmethod
        def connect():
            return Connection()

    monkeypatch.setenv("WHATSAPP_EMBEDDED_SIGNUP_ENABLED", "true")
    monkeypatch.setenv("WHATSAPP_COEXISTENCE_SYNC_ENABLED", "true")
    monkeypatch.setattr(signup, "engine", Engine())
    monkeypatch.setattr(signup, "_require_enabled", lambda: None)
    monkeypatch.setattr(
        signup,
        "connection_access_token",
        lambda _connection_id: "synthetic-token",
    )

    def dispatch_sync(**kwargs):
        dispatched.append(kwargs["sync_type"])
        return {"sync_type": kwargs["sync_type"], "status": "accepted"}

    monkeypatch.setattr(signup, "_request_one_time_sync", dispatch_sync)
    monkeypatch.setattr(
        signup.requests,
        "post",
        lambda *_args, **_kwargs: pytest.fail(
            "the test must not make a Meta request"
        ),
    )

    result = signup.start_coexistence_sync(
        2,
        signup.CoexistenceSyncConfirmation(
            confirm_history_and_contacts=True,
        ),
        ADMIN,
    )

    assert dispatched == ["contacts", "history"]
    assert result == {
        "sync_requests": [
            {"sync_type": "contacts", "status": "accepted"},
            {"sync_type": "history", "status": "accepted"},
        ],
    }
