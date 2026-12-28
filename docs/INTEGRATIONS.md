# Optional integrations

ShortForge's integration layer is an optional OAuth connection foundation, not a media publishing or processing feature. It registers provider metadata, starts authorization-code flows, validates one-time OAuth state, encrypts returned credentials, and lets an administrator remove a local connection. It does **not** call provider APIs to publish clips, upload cloud files, translate captions, or generate dubbed audio. The API reports this as `api_operations: "not_implemented"`; do not treat an OAuth connection as proof that an operation works.

## Providers

| Provider | Category | OAuth scopes |
|---|---|---|
| YouTube | Social publishing | `youtube.upload` |
| TikTok | Social publishing | `user.info.basic`, `video.publish` |
| Instagram Reels | Social publishing | `instagram_basic`, `instagram_content_publish`, `pages_show_list` |
| Google Drive | Cloud storage | `drive.file` |
| Google Cloud Translation | Caption translation | `cloud-translation` |
| AI voice dubbing | Voice dubbing | Unavailable: no OAuth-capable provider is configured |

These are official provider authorization endpoints/scopes. Access to APIs can require app review, account eligibility, project configuration, billing, and additional consent. The OAuth flow currently uses one configured OAuth app per provider family and one shared Google OAuth app for Google products.

Provider documentation:

- [YouTube Data API authorization](https://developers.google.com/youtube/v3/guides/auth/server-side-web-apps)
- [TikTok Login Kit for Web](https://developers.tiktok.com/doc/login-kit-web)
- [Instagram Graph API content publishing](https://developers.facebook.com/docs/instagram-platform/instagram-graph-api/content-publishing/)
- [Google Drive API](https://developers.google.com/drive/api/guides/about-sdk)
- [Google Cloud Translation REST API](https://cloud.google.com/translate/docs/reference/rest)

## Setup

1. Install the optional token-encryption dependency: `pip install -r requirements-integrations.txt`.
2. Register OAuth clients with the relevant providers and set the client ID/secret environment variables shown in `.env.example`.
3. Generate a Fernet key with `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"` and set `SHORTFORGE_TOKEN_ENCRYPTION_KEY`.
4. Set `SHORTFORGE_PUBLIC_URL` to the exact origin used to access ShortForge. Register `{SHORTFORGE_PUBLIC_URL}/api/integrations/oauth/callback` as the callback URL in each OAuth client. For Meta, also set `META_GRAPH_API_VERSION` to a currently supported version from its developer documentation.
5. Set `SHORTFORGE_API_KEY` for any deployment beyond a trusted local machine. Use HTTPS and set `SHORTFORGE_COOKIE_SECURE=true` when deployed behind HTTPS.
6. Open `GET /api/integrations` to inspect providers, then `POST /api/integrations/{provider}/authorize` to receive the provider authorization URL.

The provider credentials, Fernet key, and OAuth access/refresh tokens are secrets. OAuth client credentials are read from environment variables, never persisted by ShortForge. Returned tokens are encrypted using the Fernet key before being written to SQLite, and are not returned by the API. Keep the encryption key stable and back it up securely: losing or rotating it makes previously stored connections unreadable. Removing a connection deletes its local encrypted token; provider-side authorization may need to be revoked separately in the provider account.

The application currently has a single-admin model, not per-user integration isolation. Do not expose integration routes to untrusted users. Do not commit `.env` files, OAuth secrets, encryption keys, token database contents, or provider credentials.

On upgrade, the app creates the integration tables alongside the existing SQLite schema; existing projects are unchanged. No token database migration is needed.

## Validation and limitations

Automated tests cover catalog metadata, OAuth URL parameters, one-time state/expiry, mocked callback handling, and encrypted persistence. They do not contact providers. Publishing, cloud file transfer, translation, and dubbing must remain marked unimplemented until the actual API operation is implemented and tested against a provider-approved developer application and eligible account. TikTok and Meta publishing in particular may require app review and publishing scopes.

AI voice dubbing remains unavailable because the selected requirement is OAuth-only and no provider has been chosen whose official dubbing API supports that authorization model. Do not substitute an API key or claim dubbing support without an explicit product decision.
