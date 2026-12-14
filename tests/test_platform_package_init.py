from __future__ import annotations

import subprocess
import sys


def test_platform_package_exports_are_lazy_and_legacy_names_remain_available():
    script = (
        "import sys; import astrakeys_platform; "
        "assert 'astrakeys_platform.audio' not in sys.modules; "
        "from astrakeys_platform import KeyboardBackend, MidiOutputService; "
        "assert KeyboardBackend is not None and MidiOutputService is not None; "
        "assert 'astrakeys_platform.midi' in sys.modules"
    )
    subprocess.run([sys.executable, "-c", script], check=True)
