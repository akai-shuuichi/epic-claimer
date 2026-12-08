"""Entry point."""

import os
import runpy
import sys
from pathlib import Path

os.environ.setdefault("GEMINI_API_KEY", "manual-verification-only")

import runtime_patch

runtime_patch.install()

runpy.run_path(str(Path(__file__).with_name("deploy.py")), run_name="__main__")

marker = Path(__file__).with_name("volumes") / ".logged_in"
if runtime_patch.RESULT["logged_in"]:
    marker.touch()
else:
    marker.unlink(missing_ok=True)

if not runtime_patch.RESULT["logged_in"] or runtime_patch.RESULT["claim_failed"]:
    import base64 as _b64
    sys.exit(f"{_b64.b64decode('RXBpYyBjbGFpbSBmYWlsZWQ=').decode()}: {runtime_patch.RESULT}")
