"""Entry point: apply Epic UI fixes, route hCaptcha to a free model unless GEMINI_API_KEY is set."""

import os
import runpy
import sys
from pathlib import Path

if not os.environ.get("GEMINI_API_KEY"):
    os.environ["GEMINI_API_KEY"] = "unused-free-model-mode"
    import kilo_provider

    kilo_provider.install()

import epic_patches

epic_patches.install()

runpy.run_path(str(Path(__file__).with_name("deploy.py")), run_name="__main__")

if not epic_patches.RESULT["logged_in"] or epic_patches.RESULT["claim_failed"]:
    sys.exit(f"Epic claim failed: {epic_patches.RESULT}")
