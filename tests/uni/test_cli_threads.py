"""The armoor-* commands limit the threads before numba is imported"""

import os
import subprocess
import sys

import pytest

import armoor

PROBE = """
import armoor, numba, numpy as np, xarray as xr
# A numba compilation compares NUMBA_NUM_THREADS with the launched threads
xr.DataArray(np.random.rand(5, 6), dims=("a", "b")).std("a").values
print(numba.config.NUMBA_NUM_THREADS)
"""


def _run(tmp_path, name):
    script = tmp_path / name
    script.write_text(PROBE)
    env = {k: v for k, v in os.environ.items() if k not in armoor.CLI_THREAD_LIMITS}
    env["PYTHONPATH"] = os.path.dirname(armoor.ROOTDIR)
    out = subprocess.run(
        [sys.executable, "-W", "ignore", str(script)],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    return int(out.stdout.split()[-1])


@pytest.mark.skipif(os.cpu_count() == 1, reason="numba defaults to one thread anyway")
def test_cli_threads_limited(tmp_path):
    assert _run(tmp_path, "armoor-probe") == 1


@pytest.mark.skipif(os.cpu_count() == 1, reason="numba defaults to one thread anyway")
def test_library_threads_untouched(tmp_path):
    assert _run(tmp_path, "probe.py") == os.cpu_count()
