# ShortForge agent instructions

ShortForge is an independent, clean-room, local-first video clipping project. Do not copy proprietary code, branding, UI assets, prompts, or private models from commercial products.

## Working rules

- Work on a dedicated branch and open a pull request. Never push directly to `main`, force-push, or merge your own PR.
- Read `README.md`, `docs/DEVELOPMENT_STATUS.md`, and the relevant code/tests before making changes.
- Keep each task narrowly scoped. Do not bundle unrelated refactors or silently change public API behavior.
- Before coding, state the likely root cause/design and list the files to change. If the task is an audit, do not edit code unless explicitly asked.
- Do not claim a feature is implemented unless it actually works end-to-end. Update docs and development status to match reality.
- Keep optional integrations optional. Do not add paid APIs, API keys, external services, or model downloads that are required for the basic local workflow.
- Do not commit source videos, generated media, model weights, credentials, personal data, or private logs.
- Do not add social-platform scraping or unofficial publishing automation. Any publishing integration must use official APIs, OAuth, least-privilege scopes, and explicit user authorization.
- Treat uploads as untrusted input. Validate file contents, sizes, formats, path handling, and FFmpeg arguments. Do not expose filesystem paths, private transcripts, or asset paths via API responses.
- Preserve the local-first design and SQLite data. Add migrations for schema changes instead of silently breaking existing databases.
- Keep Windows, macOS, and Linux in mind. Avoid POSIX-only assumptions in paths and commands.
- Use synthetic media for automated tests; never require a real person's footage.

## Required validation

For Python or backend changes:
- Run `pytest -q`.
- Add tests for new behavior and failure cases.
- When touching media processing, exercise FFmpeg/FFprobe with synthetic video and audio fixtures.

For browser changes:
- Check the JavaScript syntax using the existing CI step.
- Test the actual browser flow when feasible, including auth-required and auth-disabled modes.

For packaging or deployment changes:
- Build the Docker image.
- Verify that Docker Compose persists both uploads and the SQLite database.
- Keep the default bind address on localhost unless the operator explicitly configures a public reverse proxy.

## Pull request expectations

A PR must explain:
1. The user problem and root cause.
2. What changed and what did not change.
3. Tests run, with real pass/fail output.
4. Remaining limitations or required credentials/model assets.
5. Upgrade and migration implications.

Do not use misleading words such as "full parity", "viral AI", "continuous face tracking", "secure SaaS", or "production-ready" unless those claims are demonstrated by tests and implementation.
