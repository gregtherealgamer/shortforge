from __future__ import annotations

import os


class TokenEncryptionError(RuntimeError):
    pass


def _fernet():
    key = os.getenv("SHORTFORGE_TOKEN_ENCRYPTION_KEY", "").strip()
    if not key:
        raise TokenEncryptionError("Configure SHORTFORGE_TOKEN_ENCRYPTION_KEY before connecting an integration.")
    try:
        from cryptography.fernet import Fernet

        return Fernet(key.encode("ascii"))
    except (ImportError, ValueError, UnicodeEncodeError) as exc:
        raise TokenEncryptionError(
            "Token encryption is unavailable or SHORTFORGE_TOKEN_ENCRYPTION_KEY is invalid."
        ) from exc


def encrypt_tokens(tokens: str) -> str:
    return _fernet().encrypt(tokens.encode("utf-8")).decode("ascii")


def decrypt_tokens(encrypted_tokens: str) -> str:
    fernet = _fernet()
    try:
        from cryptography.fernet import InvalidToken

        return fernet.decrypt(encrypted_tokens.encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError, UnicodeEncodeError, UnicodeDecodeError) as exc:
        raise TokenEncryptionError("Stored integration credentials could not be decrypted.") from exc
