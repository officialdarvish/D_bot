# Frontend exports and release validation

D BOT's normal Docker installer rebuilds the frontend from the source and Node lockfile. Do not copy an old `frontend_out` from another build. Release ZIP files from the official validation workflow contain the exact Git source snapshot and one fresh `frontend_out` export of that same version/build, not the historical generated trees in the repository.

For a **direct source** installation (without Docker), from the project root run:

```bash
python -m app.core.frontend_artifact build
python -m app.core.frontend_artifact verify
```

This runs `npm ci` in `frontend`, removes the previous generated `frontend/out`, builds, and replaces `frontend_out` as a whole. Restart the API process after the successful build. Do not commit generated export changes: the frontend source and lockfile are the build inputs. If using a downloaded official release ZIP, its included `frontend_out` is already built; verify it and compare the ZIP's SHA-256 with the provided checksum file.

The export stamp checks VERSION, Build, frontend source (when present) and every exported asset. A missing, old, or mixed export is not served by the API. Bot and JSON APIs are not disabled by a missing UI export. This stamp is a consistency check, not a signature; use authorized project source and verify the release checksum.

## Release gate

Before the publishing job can run, the official workflow validates the exact build metadata, installs pinned test dependencies and the locked Node dependencies, runs TypeScript and Node tests, builds the fresh export, runs the backend regression suite and builds/verifies the Docker runtime. The publishing job receives only the validated ZIP and checksum. It cannot run if validation fails. Existing published tags are not overwritten. OCR visual tests require optional Chromium/OCR dependencies and are reported separately if skipped; live networks and VPS deployment are not tested by the workflow.
