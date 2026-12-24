# Releasing dum-tum

dum-tum is published in two places from the same repo:

- **npm**: `dum-tum` — `npx dum-tum` always runs the latest published version
- **GitHub**: tags + releases at https://github.com/arjunagi-a-rehman/dum-tum/releases

## npm trusted publisher setup

The release workflow uses [npm trusted publishing](https://docs.npmjs.com/trusted-publishers/) with GitHub OIDC, so no long-lived npm token is stored in the repository. After `.github/workflows/npm-publish.yml` is on `main`, open the `dum-tum` package settings on npmjs.com and add a GitHub Actions trusted publisher with:

- **Organization or user**: `arjunagi-a-rehman`
- **Repository**: `dum-tum`
- **Workflow filename**: `npm-publish.yml`
- **Environment name**: leave blank
- **Allowed actions**: allow direct `npm publish`

A newly created configuration must complete its first successful publish within 2 days. Configure it immediately before the next release; if it expires before that publish, remove the expired configuration and recreate it.

Trusted publishing automatically generates provenance attestations. Do not add an `NPM_TOKEN` or `NODE_AUTH_TOKEN` to the workflow.

## Release checklist

1. Start from an up-to-date `main`, never from a feature branch:
   ```bash
   git switch main
   test -z "$(git status --porcelain)"
   git fetch origin
   git pull --ff-only origin main
   test "$(git rev-parse HEAD)" = "$(git rev-parse origin/main)"
   ```
2. Make sure the audited `main` tree passes every release gate:
   ```bash
   bash tests/run-tests.sh
   ```
   On macOS, also exercise the Bash 5 PTY test in Linux:
   ```bash
   docker run --rm -v "$PWD:/repo:ro" -w /repo python:3.12-slim \
     python -m unittest \
     tests.test_shell_interactive.InteractiveAdapterTest.test_bash_confirmation_flow -v
   ```
3. Create a release branch with `git switch -c chore/release-X.Y.Z`, then bump `version` in `package.json` (semver).
   Review README and SECURITY disclosures if shell behavior, transmitted context, or provider handling changed.
4. Verify that the version has not already been published, then inspect the exact package contents from the clean audited tree:
   ```bash
   VERSION="$(node -p "require('./package.json').version")"
   npm view "dum-tum@$VERSION" version
   npm pack --dry-run
   ```
   The `npm view` command must report that the version does not exist. Any other error must be investigated rather than treated as an unpublished version. Review the complete `npm pack --dry-run` file list and confirm it comes from the intended `main` commit.
5. Commit the bump and open a version-bump PR:
   ```bash
   git add package.json && git commit -m "chore: bump version to X.Y.Z"
   git push -u origin chore/release-X.Y.Z
   gh pr create --base main --title "chore: bump version to X.Y.Z" --body "Bump the audited release version; full suite and package contents verified."
   ```
   Wait for review and required checks, then merge the PR through GitHub. Refresh and reverify the resulting `main` before tagging:
   ```bash
   git switch main
   test -z "$(git status --porcelain)"
   git fetch origin
   git pull --ff-only origin main
   test "$(git rev-parse HEAD)" = "$(git rev-parse origin/main)"
   ```
   Run `bash tests/run-tests.sh` and `npm pack --dry-run` again on this merged tree, and verify `package.json` contains the intended version.
6. Tag the verified `main` commit, check the tag target, and push it:
   ```bash
   git tag -a vX.Y.Z -m "vX.Y.Z — <short title>"
   test "$(git rev-list -n 1 vX.Y.Z)" = "$(git rev-parse main)"
   git push origin vX.Y.Z
   ```
7. Create a stable GitHub release with notes, not a prerelease. Require the tag pushed in the previous step so a missing or mistyped tag cannot select an unverified commit:
   ```bash
   gh release create vX.Y.Z --verify-tag --title "vX.Y.Z — <short title>" --notes "<release notes>"
   ```
   Publishing the release triggers `.github/workflows/npm-publish.yml`. The workflow verifies that the tag belongs to `main` and matches the package version, reruns the release gates, and publishes through npm trusted publishing. Prereleases are skipped.
8. Wait for the workflow run tied to the release commit and exact tag, then monitor it. The bounded loop allows the release event to appear without selecting an older run or a prerelease run that shares the commit:
   ```bash
   RELEASE_SHA="$(git rev-list -n 1 vX.Y.Z)"
   RUN_ID=""
   for _ in {1..30}; do
     RUN_ID="$(gh run list --workflow npm-publish.yml --event release --commit "$RELEASE_SHA" --limit 20 --json databaseId,headBranch --jq '.[] | select(.headBranch == "vX.Y.Z") | .databaseId' | head -n 1)"
     [ -n "$RUN_ID" ] && break
     sleep 10
   done
   test -n "$RUN_ID"
   gh run watch --exit-status "$RUN_ID"
   ```
9. Verify both public release targets and their commit:
   ```bash
   npm view dum-tum@X.Y.Z version dist-tags.latest gitHead dist.shasum --json
   gh release view vX.Y.Z
   test "$(git rev-list -n 1 vX.Y.Z)" = "$(git rev-parse origin/main)"
   ```

## Weekly model check

`.github/workflows/model-check.yml` runs `scripts/check-models.py` every Monday. It checks every default and menu model id for OpenRouter, OpenAI, Anthropic, and Gemini against the providers' public model or deprecation pages. Two gaps remain: OpenAI lists only deprecated models, so a mistyped OpenAI id passes, and any Gemini id ending in `-latest` passes because Google's page does not track aliases. No API keys are involved. A failed run emails whoever last changed its schedule, and the job summary lists each id.

- **Exit 1, retired, missing, or shutting down within 45 days**: pick a replacement from the provider's page, update `_fx_default_model` in `src/fixit-common.sh` and `suggested_models` in `install.sh`, then publish a release. Users do not get the new ids until it is on npm.
- **Exit 2, could not verify**: nothing is known to be retired, but at least one id was not checked. Rerun the workflow first. If it fails again, open the source page: either it changed format and the parser in `scripts/check-models.py` needs updating, or the script could no longer read the two functions above.

Run it locally with `python3 scripts/check-models.py`, or on GitHub with `gh workflow run model-check.yml`.

GitHub pauses scheduled workflows in public repositories after 60 days without repository activity, so silence is not proof that the models are fine. After a quiet period, turn it back on with `gh workflow enable model-check.yml` and run it once.

## Notes

- npm versions are immutable — never reuse a version number. If you botch a publish, bump the version and republish.
- `.npmignore` excludes `__pycache__/` and `*.pyc` from the tarball. Verify contents before publishing with `npm pack --dry-run`.
- `npx github:arjunagi-a-rehman/dum-tum` runs **main branch HEAD**, not a release. Pin with `#vX.Y.Z` if you need a specific tag.
- `npx dum-tum` (no `github:` prefix) runs the npm-published code, which is the release.
- Merging functionality into `main` does not make it available through `npx dum-tum`; users receive it only after a new version is published to npm's `latest` dist-tag.
