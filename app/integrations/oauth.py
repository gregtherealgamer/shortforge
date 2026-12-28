from __future__ import annotations

import json
import os
import re
import secrets
import time
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from fastapi import APIRouter, HTTPException, Query

from .. import storage
from .crypto import TokenEncryptionError, encrypt_tokens
from .providers import PROVIDERS, PROVIDER_BY_ID, OAuthProvider

router = APIRouter(prefix="/api/integrations", tags=["integrations"])
OAUTH_STATE_TTL_SECONDS = 600
TOKEN_RESPONSE_LIMIT = 64 * 1024


def _redirect_uri() -> str:
    public_url = os.getenv("SHORTFORGE_PUBLIC_URL", "http://localhost:8000").strip().rstrip("/")
    if not public_url.startswith(("http://", "https://")):
        raise HTTPException(503, "SHORTFORGE_PUBLIC_URL must be an HTTP(S) URL.")
    return f"{public_url}/api/integrations/oauth/callback"


def _provider(provider_id: str) -> OAuthProvider:
    provider = PROVIDER_BY_ID.get(provider_id)
    if not provider:
        raise HTTPException(404, "Integration provider not found.")
    return provider


def _client_credentials(provider: OAuthProvider) -> tuple[str, str]:
    if not provider.oauth_supported:
        raise HTTPException(501, "This integration has no OAuth provider configured.")
    if not provider.client_id_env or not provider.client_secret_env:
        raise HTTPException(501, "This integration has no OAuth client configuration.")
    client_id = os.getenv(provider.client_id_env, "").strip()
    client_secret = os.getenv(provider.client_secret_env, "").strip()
    missing = [
        name for name, value in (
            (provider.client_id_env, client_id),
            (provider.client_secret_env, client_secret),
            *((name, os.getenv(name, "").strip()) for name in provider.required_env),
        )
        if not value
    ]
    if missing:
        raise HTTPException(503, f"Configure OAuth settings for {provider.name}: {', '.join(missing)}.")
    return client_id, client_secret


def _versioned_url(url: str) -> str:
    if "{api_version}" not in url:
        return url
    version = os.getenv("META_GRAPH_API_VERSION", "").strip()
    if not re.fullmatch(r"v\d+\.\d+", version):
        raise HTTPException(503, "Set META_GRAPH_API_VERSION to a currently supported Meta Graph API version.")
    return url.format(api_version=version)


def _encrypt_tokens(tokens: dict) -> str:
    try:
        return encrypt_tokens(json.dumps(tokens, separators=(",", ":"), ensure_ascii=True))
    except TokenEncryptionError as exc:
        raise HTTPException(503, str(exc)) from exc


@router.get("")
def list_integrations() -> dict:
    connected = storage.list_connected_integrations()
    return {
        "integrations": [
            {
                "id": provider.id,
                "name": provider.name,
                "category": provider.category,
                "oauth_supported": provider.oauth_supported,
                "configured": provider.configured,
                "connected": provider.id in connected,
                "api_operations": "not_implemented",
                "documentation_url": provider.documentation_url,
            }
            for provider in PROVIDERS
        ]
    }


@router.post("/{provider_id}/authorize")
def begin_authorization(provider_id: str) -> dict[str, str]:
    provider = _provider(provider_id)
    client_id, _ = _client_credentials(provider)
    # Fail before redirecting so users do not authorize a connection that cannot be stored safely.
    _encrypt_tokens({"check": "encryption-ready"})
    redirect_uri = _redirect_uri()
    state = secrets.token_urlsafe(32)
    storage.save_oauth_state(state, provider.id, int(time.time()) + OAUTH_STATE_TTL_SECONDS)
    parameters = {
        provider.client_id_parameter: client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": " ".join(provider.scopes),
        "state": state,
    }
    if provider.id in {"youtube", "google_drive", "google_translate"}:
        parameters["access_type"] = "offline"
        parameters["include_granted_scopes"] = "true"
    authorization_url = _versioned_url(provider.authorization_url)
    return {"authorization_url": f"{authorization_url}?{urlencode(parameters)}"}


def _exchange_code(provider: OAuthProvider, code: str, redirect_uri: str) -> dict:
    client_id, client_secret = _client_credentials(provider)
    if not provider.token_url:
        raise HTTPException(501, "This integration has no OAuth token endpoint configured.")
    body = {
        provider.client_id_parameter: client_id,
        "client_secret": client_secret,
        "code": code,
        "grant_type": "authorization_code",
        "redirect_uri": redirect_uri,
    }
    request = Request(
        _versioned_url(provider.token_url),
        data=urlencode(body).encode("ascii"),
        headers={"Accept": "application/json", "Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    try:
        with urlopen(request, timeout=15) as response:
            raw = response.read(TOKEN_RESPONSE_LIMIT + 1)
    except HTTPError as exc:
        raise HTTPException(502, f"{provider.name} OAuth token exchange failed (HTTP {exc.code}).") from exc
    except (URLError, TimeoutError) as exc:
        raise HTTPException(502, f"{provider.name} OAuth token endpoint is unavailable.") from exc
    if len(raw) > TOKEN_RESPONSE_LIMIT:
        raise HTTPException(502, f"{provider.name} returned an oversized OAuth response.")
    try:
        payload = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HTTPException(502, f"{provider.name} returned an invalid OAuth response.") from exc
    if isinstance(payload, dict) and isinstance(payload.get("data"), dict):
        payload = payload["data"]
    if not isinstance(payload, dict) or not payload.get("access_token"):
        raise HTTPException(502, f"{provider.name} OAuth response did not contain an access token.")
    return payload


@router.get("/oauth/callback")
def oauth_callback(
    state: str = Query(min_length=32, max_length=256),
    code: str | None = Query(default=None, max_length=4096),
    error: str | None = Query(default=None, max_length=256),
) -> dict[str, str | bool]:
    provider_id = storage.consume_oauth_state(state, int(time.time()))
    if provider_id is None:
        raise HTTPException(400, "OAuth state is invalid, expired, or already used.")
    provider = _provider(provider_id)
    if error:
        raise HTTPException(400, f"{provider.name} authorization was denied.")
    if not code:
        raise HTTPException(400, "OAuth callback did not include an authorization code.")
    token_payload = _exchange_code(provider, code, _redirect_uri())
    encrypted = _encrypt_tokens(token_payload)
    storage.save_integration_tokens(
        provider.id,
        encrypted,
        datetime.now(timezone.utc).isoformat(),
    )
    return {"provider": provider.id, "connected": True}


@router.delete("/{provider_id}")
def disconnect_integration(provider_id: str) -> dict[str, str | bool]:
    provider = _provider(provider_id)
    removed = storage.delete_integration(provider.id)
    return {"provider": provider.id, "disconnected": removed}
