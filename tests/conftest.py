"""Test setup shared by all tests; pytest reads this file before any test module.

The interface and the case code read config.local.toml (case folder, truth files, stream
caches, reviewer endpoint). The tests must never use the real one: they would read and
write real case data, and they would pass or fail depending on what is on this machine.
So before anything imports cases/config.py, GEOHITL_CONFIG points to a temporary config
with an empty case folder, no truth, empty caches and no reviewer.
"""

import os
import shutil
import tempfile
from pathlib import Path

_TEST_FOLDER = Path(tempfile.mkdtemp(prefix="geohitl_tests_"))
_CONFIG = _TEST_FOLDER / "config.test.toml"
_CONFIG.write_text(
    f'case_dir = "{(_TEST_FOLDER / "cases").as_posix()}"\n'
    "show_truth = false\n"
    "truth_files = []\n"
    "[streams]\n"
    f'plonk_cache = "{(_TEST_FOLDER / "plonk").as_posix()}"\n'
    f'globe_cache = "{(_TEST_FOLDER / "globe").as_posix()}"\n',
    encoding="utf-8")
os.environ["GEOHITL_CONFIG"] = str(_CONFIG)


def pytest_unconfigure(config):
    """Remove the temporary folder when the test run ends."""
    shutil.rmtree(_TEST_FOLDER, ignore_errors=True)
