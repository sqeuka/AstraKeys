# AstraKeys release policy

AstraKeys does not automatically merge pull requests. Publishing a release requires an explicit release request.

## Pull request handling

- CI checks PRs, but a successful check never merges a PR by itself.
- Changes remain in a reviewable pull request until a maintainer merges them.
- Bug-fix and feature-agent automation may create PRs, but it must not merge them, change release versions, create tags, or publish releases.
- Human review is required before merging.

## Release handling

The `.github/workflows/build.yml` workflow can be started in either of two ways from `main`:

1. A maintainer manually dispatches `Build and Release AstraKeys` from GitHub Actions, optionally entering a version.
2. A maintainer pushes an explicit marker commit whose subject is `release-request: vMAJOR.MINOR.PATCH` and which adds the matching `.release-request-vMAJOR.MINOR.PATCH` file. That marker starts the release workflow directly; the workflow itself runs the required compilation, lint, regression, native packaging and smoke checks before it can publish.

A normal push, a PR, passing PR checks, merging a PR, or an automatic feedback batch does not publish a release.

The release workflow calculates/validates the version and then:

- compiles, lints and runs regression tests;
- builds and smoke-tests the Windows Full and Lite executables on a Windows runner;
- uploads Full and Lite as two independent build artifacts, so users can download only the edition they need;
- generates a SHA-256 file, build manifest and provenance attestation for each executable;
- publishes one stable GitHub Release containing only the Windows Full/Lite assets after the Windows build and checks succeed.

Lite is intended to be the smaller download: it excludes the Chromium-based Qt WebEngine component and the bundled catalogue. The Windows build checks that the Lite package is smaller than Full.

Linux, macOS and Android source/build targets are intentionally excluded from the current public release workflow. A separate Android CI build may produce a workflow artifact, but it is not a public release asset. Other platform packaging code is retained for possible future work and must not be presented as a currently supported download.

## Emergency pause

Set the repository variable `RUN_WF=false` to block release runs. When unset or `true`, explicit release requests are allowed.

## Ownership

Only a maintainer should merge reviewed PRs and deliberately dispatch a release or create a release-request marker. Feedback automation is limited to creating reviewable PRs.
