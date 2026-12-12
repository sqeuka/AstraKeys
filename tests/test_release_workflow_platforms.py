def test_release_workflow_builds_and_publishes_native_unix_packages():
    from pathlib import Path

    repository_root = Path(__file__).resolve().parents[1]
    workflow_path = repository_root / ".github" / "workflows" / "build.yml"
    workflow = workflow_path.read_text(encoding="utf-8")

    assert "  unix-build:" in workflow
    assert "target: linux-x86_64" in workflow
    assert "target: macos-arm64" in workflow
    assert (
        "needs: [gate, prepare_release, build, publish-windows-preview, "
        "android-build, unix-build]" in workflow
    )
    assert "publish-windows-preview:" in workflow
    assert "prerelease: true" in workflow
    assert "prerelease: false" in workflow
    assert "Windows preview (Full + Lite)" in workflow

    # Each edition is a separate downloadable Actions artifact. Users should
    # never have to download the other edition just to install their choice.
    assert "name: AstraKeys-windows-x64-full" in workflow
    assert "name: AstraKeys-windows-x64-lite" in workflow
    assert "name: AstraKeys-${{ matrix.target }}-full" in workflow
    assert "name: AstraKeys-${{ matrix.target }}-lite" in workflow
    assert "name: AstraKeys-windows-x64\n" not in workflow
    assert "name: AstraKeys-${{ matrix.target }}\n" not in workflow
    assert "dist/AstraKeys-full-${{ matrix.target }}*" in workflow
    assert "dist/AstraKeys-lite-${{ matrix.target }}*" in workflow

    for asset in (
        "AstraKeys-full-linux-x86_64.tar.gz",
        "AstraKeys-lite-linux-x86_64.tar.gz",
        "AstraKeys-full-macos-arm64.zip",
        "AstraKeys-lite-macos-arm64.zip",
    ):
        assert f"release/{asset}" in workflow

    assert "Generate Linux Full build provenance" in workflow
    assert "Generate macOS Full build provenance" in workflow

def test_pr_verification_workflow_uploads_full_and_lite_separately():
    from pathlib import Path

    repository_root = Path(__file__).resolve().parents[1]
    workflow_path = repository_root / ".github" / "workflows" / "tests.yml"
    workflow = workflow_path.read_text(encoding="utf-8")

    assert "name: AstraKeys-windows-x64-full" in workflow
    assert "name: AstraKeys-windows-x64-lite" in workflow
    assert "name: AstraKeys-macos-${{ runner.arch }}-full" in workflow
    assert "name: AstraKeys-macos-${{ runner.arch }}-lite" in workflow
    assert "name: AstraKeys-linux-${{ runner.arch }}-full" in workflow
    assert "name: AstraKeys-linux-${{ runner.arch }}-lite" in workflow
    assert "AstraKeys-full-lite-windows-x64" not in workflow

