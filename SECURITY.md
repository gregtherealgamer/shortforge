# Security

ShortForge is an early-stage, single-user local application.

## Deployment guidance

- Docker Compose binds to `127.0.0.1:8000` by default.
- Set a long, unique `SHORTFORGE_API_KEY` before exposing the app through a reverse proxy.
- Serve the app only over HTTPS and set `SHORTFORGE_COOKIE_SECURE=true`.
- Do not share one API key with untrusted users. The current key gate is single-admin protection, not multi-user authentication or tenant isolation.
- Keep the SQLite database, uploaded sources, generated clips, model cache and backups private.
- Back up `storage/` before upgrades or cleanup.
- Set a sensible upload limit and disk quota. Video processing can use substantial CPU, RAM and disk.
- Do not run the app with write access to sensitive host directories.

## Reporting a vulnerability

Please report suspected vulnerabilities privately to the repository owner through GitHub's private vulnerability reporting feature. Do not publish exploit details, API keys, private footage, or personal information in public issues.

The project is an MVP and does not yet claim production-grade multi-user isolation, rate limiting, distributed job controls, or hardened public SaaS deployment.
