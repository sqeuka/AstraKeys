def test_release_workflow_builds_and_publishes_windows_only_packages():
    from pathlib import Path

    repository_root = Path(__file__).resolve().parents[1]
    build_path = repository_root / ".github" / "workflows" / "build.yml"
    tests_path = repository_root / ".github" / "workflows" / "tests.yml"
    build_workflow = build_path.read_text(encoding="utf-8")
    tests_workflow = tests_path.read_text(encoding="utf-8")

    assert "  build:" in build_workflow
    assert "  publish:" in build_workflow
    assert "needs: [gate, prepare_release, build]" in build_workflow
    assert "Publish stable Windows Full/Lite release" in build_workflow
    # Rebuilds must clear their one-time marker after a successful publication.
    assert "needs.prepare_release.outputs.rebuild_release == 'true'" in build_workflow
    assert "git rm .release-rebuild" in build_workflow
    assert "prerelease: false" in build_workflow
    assert "prerelease: true" not in build_workflow

    for job in ("android-build:", "unix-build:", "publish-windows-preview:"):
        assert job not in build_workflow

    # Full and Lite remain independent download choices.
    assert "name: AstraKeys-windows-x64-full" in build_workflow
    assert "name: AstraKeys-windows-x64-lite" in build_workflow
    for asset in (
        "AstraKeys-full.exe",
        "AstraKeys-full.exe.sha256",
        "AstraKeys-full-build.json",
        "AstraKeys-lite.exe",
        "AstraKeys-lite.exe.sha256",
        "AstraKeys-lite-build.json",
    ):
        assert f"release/{asset}" in build_workflow

    for asset in (
        "AstraKeys-Android.apk",
        "AstraKeys-full-linux-x86_64.tar.gz",
        "AstraKeys-lite-linux-x86_64.tar.gz",
        "AstraKeys-full-macos-arm64.zip",
        "AstraKeys-lite-macos-arm64.zip",
    ):
        assert asset not in build_workflow


def test_pr_verification_workflow_uploads_full_and_lite_separately():
    from pathlib import Path

    repository_root = Path(__file__).resolve().parents[1]
    workflow_path = repository_root / ".github" / "workflows" / "tests.yml"
    workflow = workflow_path.read_text(encoding="utf-8")

    assert "  package-windows:" in workflow
    assert "name: AstraKeys-windows-x64-full" in workflow
    assert "name: AstraKeys-windows-x64-lite" in workflow
    assert "Build Windows Full/Lite for manual testing" in workflow
    assert "  package-unix:" not in workflow
    assert "name: AstraKeys-macos-${{ runner.arch }}-full" not in workflow
    assert "name: AstraKeys-linux-${{ runner.arch }}-full" not in workflow
    assert "AstraKeys-full-lite-windows-x64" not in workflow
