from __future__ import annotations

import subprocess
import sys

from astrakeys_ui import vp_sheets_browser


def test_vp_sheets_browser_module_exposes_optional_webengine_state():
    assert isinstance(vp_sheets_browser.HAS_WEBENGINE, bool)
    assert callable(vp_sheets_browser.VPSheetsBrowserDialog)


def test_vp_sheets_browser_can_be_imported_without_loading_application_root():
    script = (
        "import sys; "
        "import astrakeys_ui.vp_sheets_browser; "
        "assert 'AstraKeys' not in sys.modules; "
        "assert not any(name.startswith('PyQt6.QtWebEngine') for name in sys.modules)"
    )
    subprocess.run([sys.executable, "-c", script], check=True)
