# Release Runbook

> Phase 17.1. This runbook covers source releases only. It does not deploy cloud
> infrastructure, publish container images, configure TLS, or handle production secrets.

## Release contract

- `VERSION`, `frontend/package.json`, and the FastAPI version in `backend/main.py` must match.
- Tags use strict `vMAJOR.MINOR.PATCH`; prerelease tags are intentionally unsupported in V1.
- A release tag must equal the current remote `master` HEAD, which must already be reviewed and fully green.
- GitHub Releases are immutable by policy: the workflow refuses to overwrite an existing release.
- The tag workflow alone receives job-scoped `contents: write`; all ordinary CI workflows remain read-only.
- Before creating a Release, the tag workflow requires the current `master` SHA to have successful `test`,
  `test-postgres`, `frontend-test`, `browser-e2e`, and `docker-build` check runs.

## Prepare

1. Update `VERSION`, `frontend/package.json`, and `backend/main.py` to the same version.
2. Add the new release section to `CHANGELOG.md`.
3. Run `python scripts/verify_release.py`.
4. Complete the normal full, strict, compile, security, architecture, browser E2E, Docker, and diff checks.
5. Merge or push the verified release commit to `master` and wait for all blocking CI jobs to pass.

## Publish

Run these commands from the verified `master` checkout:

```text
python scripts/verify_release.py --tag v1.0.0
git tag -a v1.0.0 -m "Bid Platform v1.0.0"
git push origin v1.0.0
```

The tag push triggers `.github/workflows/release.yml`. It validates the tag
against the repository version and creates a GitHub Release with generated notes.

## Verify

- The release workflow completed successfully.
- The release target SHA equals the intended green `master` commit.
- The GitHub Release title and generated notes are correct.
- No container image or infrastructure deployment occurred.

## Failure and rollback

- Validation failure: fix the version/changelog commit, create a new correct tag, and do not reuse a published tag.
- Workflow failure before release creation: diagnose and rerun the same workflow only if the tag and commit remain valid.
- Incorrect unpublished local tag: delete it locally and recreate it before pushing.
- Incorrect pushed tag or published release: stop and obtain explicit release-owner approval before changing remote history. Never force-push or silently replace a release.
