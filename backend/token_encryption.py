"""Authenticated encryption helpers for external integration tokens."""

from cryptography.fernet import Fernet, InvalidToken

from backend.config import (
    facebook_token_encryption_key,
    instagram_token_encryption_key,
    whatsapp_token_encryption_key,
)


def _fernet() -> Fernet:
    key = instagram_token_encryption_key().encode("ascii")
    try:
        return Fernet(key)
    except (ValueError, UnicodeEncodeError) as error:
        raise RuntimeError(
            "INSTAGRAM_TOKEN_ENCRYPTION_KEY must be a valid Fernet key"
        ) from error


def validate_token_encryption_configuration() -> None:
    _fernet()


def encrypt_integration_token(token: str) -> str:
    return _fernet().encrypt(token.encode("utf-8")).decode("ascii")


def decrypt_integration_token(encrypted_token: str) -> str:
    try:
        decrypted = _fernet().decrypt(encrypted_token.encode("ascii"))
        return decrypted.decode("utf-8")
    except (InvalidToken, ValueError, UnicodeEncodeError) as error:
        raise RuntimeError(
            "Stored Instagram token cannot be decrypted") from error


def _facebook_fernet() -> Fernet:
    key = facebook_token_encryption_key().encode("ascii")
    try:
        return Fernet(key)
    except (ValueError, UnicodeEncodeError) as error:
        raise RuntimeError(
            "Facebook token encryption key must be a valid Fernet key"
        ) from error


def validate_facebook_token_encryption_configuration() -> None:
    _facebook_fernet()


def encrypt_facebook_token(token: str) -> str:
    return _facebook_fernet().encrypt(token.encode("utf-8")).decode("ascii")


def decrypt_facebook_token(encrypted_token: str) -> str:
    try:
        decrypted = _facebook_fernet().decrypt(encrypted_token.encode("ascii"))
        return decrypted.decode("utf-8")
    except (InvalidToken, ValueError, UnicodeEncodeError) as error:
        raise RuntimeError(
            "Stored Facebook token cannot be decrypted") from error


def _whatsapp_fernet() -> Fernet:
    key = whatsapp_token_encryption_key().encode("ascii")
    try:
        return Fernet(key)
    except (ValueError, UnicodeEncodeError) as error:
        raise RuntimeError(
            "WHATSAPP_TOKEN_ENCRYPTION_KEY must be a valid Fernet key"
        ) from error


def validate_whatsapp_token_encryption_configuration() -> None:
    _whatsapp_fernet()


def encrypt_whatsapp_token(token: str) -> str:
    return _whatsapp_fernet().encrypt(token.encode("utf-8")).decode("ascii")


def decrypt_whatsapp_token(encrypted_token: str) -> str:
    try:
        decrypted = _whatsapp_fernet().decrypt(encrypted_token.encode("ascii"))
        return decrypted.decode("utf-8")
    except (InvalidToken, ValueError, UnicodeEncodeError) as error:
        raise RuntimeError(
            "Stored WhatsApp token cannot be decrypted"
        ) from error

