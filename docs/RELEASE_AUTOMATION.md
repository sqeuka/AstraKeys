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

- compiles, lints and runs the regression suite on the Windows release runner;
- builds the Windows x64 Full and Lite executables;
- runs the packaged capability checks and a real Qt GUI integration test for each edition, including the home menu, all four workspaces, return navigation, theme switching and screenshots;
- uploads Full and Lite as two independent build artifacts;
- publishes one stable GitHub Release immediately after both Windows editions pass;
- attaches a SHA-256 checksum and build manifest for each executable.

Only Windows x64 Full and Lite are currently published. Android, Linux and macOS source code may remain in the repository, but their builds do not run as release jobs, they do not gate Windows publication, and their packages are not attached to releases.

Lite is intended to be the smaller download: it excludes the Chromium-based Qt WebEngine component and the bundled catalogue. The Windows build fails if the Lite package is not smaller than Full.

In-app self-update is supported only for packaged Windows editions.
## Emergency pause

Set the repository variable `RUN_WF=false` to block release runs. When unset or `true`, explicit release requests are allowed.

## Ownership

Only a maintainer should merge reviewed PRs and deliberately dispatch a release or create a release-request marker. Feedback automation is limited to creating reviewable PRs.
