# Independent technical review guide

This document is a neutral handoff for an external reviewer. It does **not** prescribe a target score. The reviewer should decide the rating from the code, tests, reproducible behaviour, and clearly stated limitations.

## Copy/paste review prompt

> Review the AstraKeys repository as an independent senior software engineer. Give it a score from 0 to 10 based on evidence, not on the author's expectations.
>
> Inspect the exact commit or pull request I provide. Do not silently substitute the default branch or the latest release. Distinguish:
> - features present in the reviewed source snapshot;
> - features included in the latest public release;
> - CI-only verification artifacts that are not public releases.
>
> Read the implementation as well as the README. Verify important claims against source code and tests. Run the available checks where your environment permits. Do not treat a passing unit-test suite as proof of hardware behaviour, and do not treat a successful package build as proof of native OS permission/input behaviour.
>
> Evaluate correctness, architecture, maintainability, tests, platform compatibility, UX, documentation, security/privacy, and distribution. Reward clear boundaries and reproducible evidence; penalize unsupported claims, stale documentation, untested critical paths, hidden regressions, and material limitations that are not disclosed.
>
> Do not give a high score merely because this document exists. Do not lower the score for limitations that are clearly disclosed and reasonable for a preview project, but explain their impact. If something cannot be verified, label it **not verified** rather than assuming success or failure.
>
> Return:
> 1. Overall score /10 and a short verdict.
> 2. A weighted score breakdown using the rubric below.
> 3. The three strongest engineering decisions, with file paths/symbols as evidence.
> 4. The most important defects, risks, or missing tests, each with severity and reproduction/evidence.
> 5. Which checks you actually ran and their results.
> 6. What must change to reach the next score band.
>
> Be specific and critical. A 10/10 is appropriate only if the reviewed snapshot justifies it; it is not a required outcome.

## Review the correct snapshot

Repository: https://github.com/sqeuka/AstraKeys

For a review of the current development work in PR #37, fetch the PR head rather than assuming that `main` contains those changes:

```bash
git clone https://github.com/sqeuka/AstraKeys.git
cd AstraKeys
git fetch origin pull/37/head:review/pr-37
git checkout review/pr-37
git rev-parse HEAD
```

Record the resulting commit SHA in the review. PR #37 is a development branch until it is merged. A green PR build is evidence for that commit, not a published release. Public release assets are published only by the repository's explicit release workflow.

## Suggested weighted rubric

| Area | Weight | What to examine |
|---|---:|---|
| Functional correctness | 25% | Note parsing, chords, timed events, pause/stop/restart, playlist persistence, MIDI conversion/export, trainer scoring, editor operations |
| Architecture and maintainability | 20% | Separation between core, application services, platform adapters and UI; dependency boundaries; lifecycle/shutdown; error handling |
| Tests and engineering quality | 20% | Meaningful unit/integration tests, edge cases, lint, type/runtime safety, CI coverage and regression protection |
| Platform compatibility and reliability | 15% | OS-specific input/window APIs, permission handling, packaging on native runners, documented unsupported paths |
| UX and documentation | 10% | Discoverability, localization, onboarding, feature accuracy, accessibility, consistency between README and code |
| Security, privacy and distribution | 10% | Local-data handling, external network use, dependency/build provenance, checksums, release separation and user-facing warnings |

Score each area from 0 to 10, apply its weight, and calculate the final score out of 10. Explain any adjustment rather than hiding it inside the arithmetic.

## Reproducible source checks

Use the repository's pinned development requirements and CI commands where possible:

```bash
python -m pip install -r requirements-dev.txt
python scripts/update_readme.py --check
python -m compileall -q AstraKeys.py astrakeys_converter.py astrakeys_app astrakeys_core astrakeys_platform astrakeys_ui scripts tests
ruff check astrakeys_app astrakeys_core astrakeys_platform astrakeys_ui astrakeys_converter.py scripts tests
pytest -q
```

On Linux CI, GUI tests run under a virtual X display:

```bash
xvfb-run -a pytest -q
```

For package verification, inspect the latest GitHub Actions run for the reviewed SHA. Confirm that the Windows Full/Lite executables were built and smoke-tested for the reviewed SHA. The current public release workflow publishes only those two editions; Android Actions artifacts and other platform build outputs are not official release downloads.

## Architecture map

- `astrakeys_core/`: reusable domain logic, note parsing, composition, MIDI conversion, recordings and trainer scoring.
- `astrakeys_app/`: application services, playback orchestration, runtime lifecycle and transport state.
- `astrakeys_platform/`: keyboard, windowing, audio, MIDI, filesystem and OS-specific adapters.
- `astrakeys_ui/`: PyQt presentation components, window composition, trainer, editor and dialogs.
- `AstraKeys.py`: desktop composition root and compatibility surface that connects the modules.
- `android/`: separate native Android companion; it is not a Python UI port.

The extraction is ongoing. Do not assume every legacy callback or UI responsibility has already left the main application module. Inspect the actual dependency direction and tests.

## Important scope and limitations to verify

- Windows is the only currently supported public release target (x64 Full/Lite EXE).
- Linux, macOS and Android code/build targets may remain in the repository for future work, but they are not included in current public releases. Do not infer end-user support from source files or CI artifacts.
- CI tests and fake-backend tests verify contracts, not actual keyboard delivery in Roblox on every computer. Manual hardware/game verification remains relevant, especially for very short timed input intervals.
- The Windows high-resolution waitable timer is intended to reduce short-sleep overshoot. It is not a guarantee of zero scheduling jitter or identical latency across systems.
- Trainer rhythm grading compares relative note onsets after the first correct note. Untimed plain-text songs do not receive a rhythm score. This is not a complete music-theory or absolute-latency assessment.
- The composition editor is a Piano Roll workflow with a quarter-beat grid, not a complete traditional staff-notation editor.
- Roblox automation may be restricted by Roblox or individual game rules. The project must not claim that account sanctions are impossible.
- Audio transcription uses optional external model backends and is approximate; inspect the actual dependencies and model requirements before treating it as an offline/default feature.

## Suggested files to inspect

Start with the tests and implementation, not just these entry points:

- `astrakeys_core/notes.py`, `astrakeys_core/playback.py`, `astrakeys_core/composition.py`, `astrakeys_core/trainer.py`
- `astrakeys_app/playback_service.py`, `astrakeys_app/application_runtime.py`, `astrakeys_app/transport_controller.py`
- `astrakeys_platform/keyboard.py`, `astrakeys_platform/windowing.py`, `astrakeys_platform/precision_wait.py`
- `astrakeys_ui/main_window_builder.py`, `astrakeys_ui/composition_editor.py`, `astrakeys_ui/trainer.py`
- Relevant tests under `tests/` and workflows under `.github/workflows/`

A useful review should leave the project with actionable findings, not just a number.
