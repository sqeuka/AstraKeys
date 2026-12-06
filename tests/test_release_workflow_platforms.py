def test_release_workflow_builds_and_publishes_native_unix_packages():
    from pathlib import Path

    repository_root = Path(__file__).resolve().parents[1]
    workflow_path = repository_root / ".github" / "workflows" / "build.yml"
    workflow = workflow_path.read_text(encoding="utf-8")

    assert "  unix-build:" in workflow
    assert "target: linux-x86_64" in workflow
    assert "target: macos-arm64" in workflow
    assert "needs: [gate, prepare_release, build, android-build, unix-build]" in workflow

    for asset in (
        "AstraKeys-full-linux-x86_64.tar.gz",
        "AstraKeys-lite-linux-x86_64.tar.gz",
        "AstraKeys-full-macos-arm64.zip",
        "AstraKeys-lite-macos-arm64.zip",
    ):
        assert f"release/{asset}" in workflow

    assert "Generate Linux Full build provenance" in workflow
    assert "Generate macOS Full build provenance" in workflow
