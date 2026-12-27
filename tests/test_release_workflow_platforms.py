def test_release_workflow_publishes_only_windows_full_and_lite_as_stable():
    from pathlib import Path

    repository_root = Path(__file__).resolve().parents[1]
    workflow_path = repository_root / ".github" / "workflows" / "build.yml"
    workflow = workflow_path.read_text(encoding="utf-8")

    assert "  build:" in workflow
    assert "runs-on: windows-2022" in workflow
    assert "  publish-windows-release:" in workflow
    assert "needs: [gate, prepare_release, build]" in workflow
    assert "prerelease: false" in workflow
    assert "make_latest: true" in workflow
    assert "id-token: write" in workflow
    assert "attestations: write" in workflow
    assert "Generate Full edition build provenance" in workflow
    assert "Generate Lite edition build provenance" in workflow
    assert "subject-path: release/AstraKeys-full.exe" in workflow
    assert "subject-path: release/AstraKeys-lite.exe" in workflow
    assert 'git commit -m "chore: clear ${RELEASE_TAG} rebuild marker"' in workflow
    assert "Windows (Full + Lite)" in workflow
    assert "Windows preview" not in workflow
    assert "prerelease: true" not in workflow

    # Full and Lite remain independent release downloads with checksums/manifests.
    assert "name: AstraKeys-windows-x64-full" in workflow
    assert "name: AstraKeys-windows-x64-lite" in workflow
    for asset in (
        "release/AstraKeys-full.exe",
        "release/AstraKeys-full.exe.sha256",
        "release/AstraKeys-full-build.json",
        "release/AstraKeys-lite.exe",
        "release/AstraKeys-lite.exe.sha256",
        "release/AstraKeys-lite-build.json",
    ):
        assert asset in workflow

    # Other platform sources may remain in the repository, but cannot gate or
    # add assets to the current Windows-only release.
    for removed_stage in ("  android-build:", "  unix-build:", "  publish:\n"):
        assert removed_stage not in workflow
    for other_platform_asset in (
        "AstraKeys-Android.apk",
        "linux-x86_64",
        "macos-arm64",
    ):
        assert other_platform_asset not in workflow

def test_pr_verification_workflow_packages_only_windows_full_and_lite():
    from pathlib import Path

    repository_root = Path(__file__).resolve().parents[1]
    workflow_path = repository_root / ".github" / "workflows" / "tests.yml"
    workflow = workflow_path.read_text(encoding="utf-8")

    assert "Build Windows EXE (PR/branch verification)" in workflow
    assert "Upload PR verification Windows Full" in workflow
    assert "Upload PR verification Windows Lite" in workflow
    assert "name: AstraKeys-windows-x64-full" in workflow
    assert "name: AstraKeys-windows-x64-lite" in workflow
    assert "AstraKeys-full-lite-windows-x64" not in workflow
    assert "package-unix:" not in workflow
    for unix_artifact in (
        "AstraKeys-macos-",
        "AstraKeys-linux-",
        "Upload macOS Full app archive",
        "Upload Linux Full app archive",
    ):
        assert unix_artifact not in workflow



def test_readme_advertises_only_windows_public_release_downloads():
    from pathlib import Path

    repository_root = Path(__file__).resolve().parents[1]
    readme = (repository_root / "README.md").read_text(encoding="utf-8")
    quick_start = readme.split("## ⚡ Quick Start", 1)[1].split(
        "### 💻 System requirements", 1
    )[0]
    android_section = readme.split(
        "### 📱 Android companion prototype", 1
    )[1].split("<details>", 1)[0]
    release_section = readme.split(
        "The `Build and Release AstraKeys` workflow", 1
    )[1].split("</details>", 1)[0]

    assert "| Windows x64 |" in quick_start
    assert "Linux x86_64 |" not in quick_start
    assert "macOS ARM64 |" not in quick_start
    assert "AstraKeys-Android.apk" not in readme
    assert "not included in current releases" in readme
    assert "not included in current public releases" in android_section
    assert "Windows x64 Full/Lite EXEs only" in release_section
    assert "Linux x86_64 Full/Lite tarballs" not in release_section

def test_closed_branch_cleanup_only_runs_for_explicit_cleanup_commit():
    from pathlib import Path

    repository_root = Path(__file__).resolve().parents[1]
    workflow = (
        repository_root / ".github" / "workflows" / "tests.yml"
    ).read_text(encoding="utf-8")

    assert "cleanup-closed-abandoned-pr-branches:" in workflow
    assert (
        "github.event.head_commit.message == "
        "'chore(repo): run SHA-guarded cleanup of abandoned closed PR branches'"
    ) in workflow

