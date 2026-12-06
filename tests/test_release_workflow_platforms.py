from pathlib import Path


REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
RELEASE_WORKFLOW = REPOSITORY_ROOT / ".github" / "workflows" / "build.yml"


def test_release_workflow_builds_and_publishes_native_unix_packages():
    workflow = RELEASE_WORKFLOW.read_text(encoding="utf-8")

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
