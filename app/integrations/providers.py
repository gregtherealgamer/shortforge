from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Literal

IntegrationCategory = Literal[
    "social_publishing",
    "cloud_storage",
    "caption_translation",
    "ai_voice_dubbing",
]


@dataclass(frozen=True)
class OAuthProvider:
    id: str
    name: str
    category: IntegrationCategory
    authorization_url: str | None
    token_url: str | None
    client_id_env: str | None
    client_secret_env: str | None
    scopes: tuple[str, ...] = ()
    client_id_parameter: str = "client_id"
    required_env: tuple[str, ...] = ()
    documentation_url: str | None = None

    @property
    def oauth_supported(self) -> bool:
        return self.authorization_url is not None and self.token_url is not None

    @property
    def configured(self) -> bool:
        if not self.oauth_supported or not self.client_id_env or not self.client_secret_env:
            return False
        configured = bool(
            os.getenv(self.client_id_env, "").strip()
            and os.getenv(self.client_secret_env, "").strip()
        )
        return configured and all(os.getenv(name, "").strip() for name in self.required_env)


PROVIDERS: tuple[OAuthProvider, ...] = (
    OAuthProvider(
        id="youtube",
        name="YouTube",
        category="social_publishing",
        authorization_url="https://accounts.google.com/o/oauth2/v2/auth",
        token_url="https://oauth2.googleapis.com/token",
        client_id_env="GOOGLE_OAUTH_CLIENT_ID",
        client_secret_env="GOOGLE_OAUTH_CLIENT_SECRET",
        scopes=("https://www.googleapis.com/auth/youtube.upload",),
        documentation_url="https://developers.google.com/youtube/v3/guides/auth/server-side-web-apps",
    ),
    OAuthProvider(
        id="tiktok",
        name="TikTok",
        category="social_publishing",
        authorization_url="https://www.tiktok.com/v2/auth/authorize/",
        token_url="https://open.tiktokapis.com/v2/oauth/token/",
        client_id_env="TIKTOK_CLIENT_KEY",
        client_secret_env="TIKTOK_CLIENT_SECRET",
        scopes=("user.info.basic", "video.publish"),
        client_id_parameter="client_key",
        documentation_url="https://developers.tiktok.com/doc/login-kit-web",
    ),
    OAuthProvider(
        id="instagram_reels",
        name="Instagram Reels",
        category="social_publishing",
        authorization_url="https://www.facebook.com/{api_version}/dialog/oauth",
        token_url="https://graph.facebook.com/{api_version}/oauth/access_token",
        client_id_env="META_APP_ID",
        client_secret_env="META_APP_SECRET",
        scopes=("instagram_basic", "instagram_content_publish", "pages_show_list"),
        required_env=("META_GRAPH_API_VERSION",),
        documentation_url="https://developers.facebook.com/docs/instagram-platform/instagram-graph-api/content-publishing/",
    ),
    OAuthProvider(
        id="google_drive",
        name="Google Drive",
        category="cloud_storage",
        authorization_url="https://accounts.google.com/o/oauth2/v2/auth",
        token_url="https://oauth2.googleapis.com/token",
        client_id_env="GOOGLE_OAUTH_CLIENT_ID",
        client_secret_env="GOOGLE_OAUTH_CLIENT_SECRET",
        scopes=("https://www.googleapis.com/auth/drive.file",),
        documentation_url="https://developers.google.com/drive/api/guides/about-sdk",
    ),
    OAuthProvider(
        id="google_translate",
        name="Google Cloud Translation",
        category="caption_translation",
        authorization_url="https://accounts.google.com/o/oauth2/v2/auth",
        token_url="https://oauth2.googleapis.com/token",
        client_id_env="GOOGLE_OAUTH_CLIENT_ID",
        client_secret_env="GOOGLE_OAUTH_CLIENT_SECRET",
        scopes=("https://www.googleapis.com/auth/cloud-translation",),
        documentation_url="https://cloud.google.com/translate/docs/reference/rest",
    ),
    OAuthProvider(
        id="voice_dubbing",
        name="AI voice dubbing",
        category="ai_voice_dubbing",
        authorization_url=None,
        token_url=None,
        client_id_env=None,
        client_secret_env=None,
        documentation_url=None,
    ),
)

PROVIDER_BY_ID = {provider.id: provider for provider in PROVIDERS}
