# Platform Notes

Problems caused by differences between Linux, Windows and macOS. Linux is proposed as the supported platform, see [PR 175](https://github.com/amosproj/amos2026ws02-engineering-knowledge-advisor/pull/175).

Add a row when a problem occurs. The notes are the basis for the Windows and macOS guide at the end of the project.

| Date | Platform | Area | Problem | Cause | Solution | Status |
|---|---|---|---|---|---|---|
| 2026-11 | Windows | Docker Compose | `COMPOSE_FILE` caused errors | Setting in `.env` | Use `compose.override.yaml` ([PR 86](https://github.com/amosproj/amos2026ws02-engineering-knowledge-advisor/pull/86)) | Fixed |
| 2026-11 | Windows | CAD conversion | GLB conversion could hang | Result was piped from a child process that could be killed early | Write the result to a temporary file ([PR 116](https://github.com/amosproj/amos2026ws02-engineering-knowledge-advisor/pull/116)) | Fixed |
| 2026-11 | Windows | Postgres | Async psycopg refuses the default event loop | Windows uses `ProactorEventLoop` by default | Start uvicorn with `--loop asyncio:SelectorEventLoop`, the tests set it themselves | Workaround |
| 2026-11 | Linux | CAD preview | Preview tests failed in CI | `libegl1` was not installed | Install `libegl1` in the API tests workflow | Fixed |
| 2026-11 | Windows | Formatting | Prettier can fail on unchanged files (simulated with `core.autocrlf=true`) | Files are checked out with CRLF | `.gitattributes` enforces LF, make a fresh clone | Fixed |
