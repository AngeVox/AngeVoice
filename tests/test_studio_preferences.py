"""Studio stays usable when a browser denies persistent preferences."""
from pathlib import Path
import subprocess

import pytest


@pytest.mark.parametrize("scenario", ["blocked", "quota"])
def test_studio_session_without_writable_browser_preferences(scenario):
    subprocess.run(
        ["node", str(Path(__file__).with_name("studio_session.mjs")), scenario],
        check=True,
        timeout=10,
    )
