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
- builds and smoke-tests Windows Full and Lite executables;
- builds and smoke-tests Linux x86_64 Full and Lite tar.gz packages on Ubuntu 24.04;
- builds and smoke-tests macOS ARM64 Full and Lite app archives on macOS 15;
- builds and tests the Android companion APK;
- uploads Windows Full, Windows Lite, Linux Full, Linux Lite, macOS Full and macOS Lite as six independent desktop build artifacts; each can be downloaded without fetching the other edition;
- publishes the desktop editions as separate release assets (one file/archive per OS and edition), so end users select only the Full or Lite package they need;
- generates per-package SHA-256 files, build manifests and provenance attestations;
- publishes one GitHub Release only when every required platform job succeeds.

Lite is intended to be the smaller download: it excludes the Chromium-based Qt WebEngine component and the bundled catalogue. Windows and Unix build scripts fail the release build if the Lite package is not smaller than Full.

Linux and macOS are preview targets at this stage. Linux global keyboard input is intended for X11/XWayland and is not supported on a native Wayland session. macOS packages are not signed or notarized yet; users may need to grant Input Monitoring and Accessibility permissions. In-app self-update is still Windows-only.

## Emergency pause

Set the repository variable `RUN_WF=false` to block release runs. When unset or `true`, explicit release requests are allowed.

## Ownership

Only a maintainer should merge reviewed PRs and deliberately dispatch a release or create a release-request marker. Feedback automation is limited to creating reviewable PRs.
