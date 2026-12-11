import os
import sys

#: Environment variables that the ``armoor-*`` commands set to 1 when unset.
#: Parallelism is achieved via multiple processes (dask workers), not
#: threads: numba's threading layer in particular is a process-wide pool
#: sized by NUMBA_NUM_THREADS (default os.cpu_count()), and concurrent dask
#: worker threads running parallel numba kernels (e.g. xoa.regrid.regrid1d,
#: see armoor.interp.vinterp) can exhaust the job's thread/process limit.
CLI_THREAD_LIMITS = (
    "OMP_NUM_THREADS",
    "MKL_NUM_THREADS",
    "OPENBLAS_NUM_THREADS",
    "NUMBA_NUM_THREADS",
)


def _is_cli():
    """Whether the process is an ``armoor-*`` command"""
    return bool(sys.argv) and os.path.basename(sys.argv[0]).startswith("armoor-")


# This must happen before numpy and numba are imported, so here, before the
# accessors below: importing xoa.sigma already launches the numba threads, and
# numba refuses another NUMBA_NUM_THREADS afterwards ("Cannot set
# NUMBA_NUM_THREADS to a different value once the threads have been
# launched"). A library user keeps the default of numba.
if _is_cli():
    for _name in CLI_THREAD_LIMITS:
        os.environ.setdefault(_name, "1")

ROOTDIR = os.path.abspath(os.path.dirname(__file__))


class ArmoorError(Exception):
    pass


LINE_COLORS = [
    '#1f77b4',
    '#ff7f0e',
    '#2ca02c',
    '#d62728',
    '#9467bd',
    '#8c564b',
    '#e377c2',
    '#7f7f7f',
    '#bcbd22',
    '#17becf',
]

CMAP_VARS = {
    "ptemp": "cmo.thermal",
    "temp": "cmo.thermal",
    "sal": "cmo.haline",
    "pdens": "cmo.dense",
    "sndspeed": "cmo.speed",
    "mld": "cmo.deep",
    "depth": "cmo.deep",
    "ssh": "cmo.delta",
    "sla": "cmo.delta",
    "eke": "viridis",
    "ke": "viridis",
    "ke_geos": "viridis",
    "mke": "viridis",
    "mke_geos": "viridis",
    "u": "cmo.delta",
    "v": "cmo.delta",
    "cgeo": "cmo.delta",
    "cspeed": "cmo.speed",
    "t2m": "cmo.thermal",
    "si10": "cmo.speed",
    "r2": "cmo.rain",
    "prmsl": "cmo.dense",
}

MINMAX_VARS = {
    "ptemp": "pos",
    "temp": "pos",
    "sal": "pos",
    "pdens": "pos",
    "sndspeed": "pos",
    "mld": "pos",
    "depth": "pos",
    "ssh": "rel",
    "sla": "rel",
    "eke": "pos",
    "ke": "pos",
    "ke_geos": "pos",
    "mke": "pos",
    "mke_geos": "pos",
    "u": "rel",
    "v": "rel",
    "cgeo": "rel",
    "cspeed": "pos",
    "t2m": "pos",
    "si10": "pos",
    "r2": "pos",
    "prmsl": "pos",
}

import armoor.accessors  # noqa: E402, F401 — registers ds.filters / ds.oceanvars / ds.coloc / ds.stats / ds.plot
