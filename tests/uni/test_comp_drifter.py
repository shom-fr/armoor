"""End-to-end test for the comp_drifter pipeline: a real drifter sample vs
a real oceanparcels particle-tracking simulation driven by the real
cmems_glo12 current sample, through armoor.cli.main.main_comp like
test_comp_hydrosection.py. Unlike the other comp_* pipelines, comp_drifter
doesn't diff comp_vars directly -- it releases a virtual particle at the
drifter's start position/time and compares its simulated trajectory
(oceanparcels) against the real drifter track."""
import numpy as np
import pandas as pd
import pytest
import xarray as xr

from armoor import ROOTDIR
from armoor.data.open_decode import register_cf

SAMPLES_DIR = ROOTDIR + "/_samples"
DRIFTER_SAMPLE = SAMPLES_DIR + "/GL_TS_DB_1301782_20260703_20260708.nc"


@pytest.fixture(scope="module", autouse=True)
def register_and_reset_cf():
    import xoa.meta as xmeta
    register_cf()
    yield
    xmeta.reset_cache(memory=True)


def run_comp_drifter(tmp_path, tbound="2026-07-03,2026-07-08", period="5d", freq="1h"):
    """Run the real comp_drifter load->coloc->preproc(parcels)->output
    pipeline once and return the path to the produced output zarr. cfg's
    otype=timeseries gets remapped internally to timeseries_drifter (see
    CompDrifter.otype_remap), landing at .../timeseries_drifter/None/all.zarr."""
    from armoor.cli.io import StageRequest
    from armoor.cli.main import main_comp, _init_heavy
    _init_heavy()

    cfgfile = tmp_path / "comp_drifter.cfg"
    cfgfile.write_text(f"""
[data]
    [[glo12]]
    name=glo12
    path="{SAMPLES_DIR}/cmems_glo12_[temp,curr].nc"
    fmt=cmems_model
    [[drifter]]
    name=drifter
    path={DRIFTER_SAMPLE}
    fmt=cmems_insitu
    platform=drifter
    ref=True
[outputs]
    fmt=png
    [[timeseries]]
    otype=timeseries
""")

    metafile = tmp_path / "metazones.cfg"
    metafile.write_text(f"""
[driftzone]
    name=driftzone
    tbound={tbound}
    polygon=(45.0,-14.0),(49,-14),(49,-7.0),(45,-7.0)
""")

    import os
    cwd = os.getcwd()
    os.chdir(tmp_path)
    try:
        main_comp(
            cfgfile=cfgfile,
            metafile=metafile,
            metazones=["driftzone"],
            func_comp="comp_drifter",
            jsonfile=tmp_path / "out.json",
            request=StageRequest(("load", "coloc", "output"), nworkers=1),
            comp_args={"period_drift": period, "freq_drift": freq, "tbound": None},
        )
        zarr_path = (
            tmp_path / "comp_drifter" / "output" / "driftzone" /
            "drifter" / "timeseries_drifter" / "None" / "all.zarr"
        )
        assert zarr_path.exists(), f"expected output not found: {zarr_path}"
        return zarr_path
    finally:
        os.chdir(cwd)


@pytest.fixture(scope="module")
def comp_drifter_run(tmp_path_factory):
    return run_comp_drifter(tmp_path_factory.mktemp("comp_drifter_run"))


def test_pipeline_produces_finite_distance_and_direction(comp_drifter_run):
    """The simulated particle's drift away from the real drifter track must
    be finite at every hourly step over the 5-day period (120 steps), and
    must start at distance 0 (particle released at the drifter's own first
    position)."""
    dt = xr.open_datatree(comp_drifter_run)
    diff = dt["glo12"]["comp"]["diff"].to_dataset()
    assert diff.sizes["time"] == 120
    assert bool(diff["distance"].notnull().all())
    assert bool(diff["direction"].notnull().all())
    assert diff["distance"].values[0] == 0.0
    dt.close()


def test_pipeline_distance_grows_over_time(comp_drifter_run):
    """A regression guard on the parcels integration actually running
    forward in time: cumulative drift distance from the real track should
    trend upward, not stay pinned near 0 (which would indicate a
    degenerate/zero current field or a broken integration)."""
    dt = xr.open_datatree(comp_drifter_run)
    distance = dt["glo12"]["comp"]["diff"].to_dataset()["distance"].values
    assert distance[-1] > distance[len(distance) // 2] > distance[10]
    dt.close()


def test_timeseries_drifter_plot_renders(comp_drifter_run):
    """PlotComp must be called with the remapped otype "timeseries_drifter"
    (not the generic "timeseries" -- that dispatches to timeseries_sel/
    timeseries_stats, which don't understand distance/direction and raise
    KeyError on "temp")."""
    from pathlib import Path

    from armoor.comp.plot import PlotComp

    pc = PlotComp(str(comp_drifter_run), "comp_drifter", "driftzone")
    pc.call("timeseries_drifter")
    pc.clean()

    assert len(pc.saved_files) == 1
    f = Path(pc.saved_files[0])
    assert f.name == "timeseries_drifter.png"
    assert f.stat().st_size > 0


@pytest.mark.parametrize("freq", ["1h", "90min", "3h", "5h", "6h", "30min"])
@pytest.mark.parametrize("irregular", [False, True])
def test_resample_drifter_times(freq, irregular):
    """The averaged positions are those of the output times: they stay on the
    track of a drifter moving at a constant speed"""
    from armoor.comp.output import _resample_drifter

    hours = np.arange(73.0)
    if irregular:
        hours[1:-1] += 0.2 * np.sin(hours[1:-1])
    times = pd.Timestamp("2026-07-03") + pd.to_timedelta(hours, "h").round("s")
    hours = (times - times[0]) / pd.Timedelta("1h")
    ds = xr.Dataset(
        {"lon": ("time", -8 + 0.01 * hours), "lat": ("time", 45 + 0.02 * hours)},
        coords={"time": times},
        attrs={"data_name": "drifter"},
    )
    res = _resample_drifter(ds, freq)

    elapsed = (res.time.values - times.values[0]) / pd.Timedelta(freq)
    np.testing.assert_allclose(elapsed, np.round(elapsed))
    res_hours = (res.time.values - times.values[0]) / pd.Timedelta("1h")
    np.testing.assert_allclose(res.lon, -8 + 0.01 * res_hours)
    np.testing.assert_allclose(res.lat, 45 + 0.02 * res_hours)
    assert res.sizes["time"] > 70 / max(pd.Timedelta(freq) / pd.Timedelta("1h"), 1) - 4
    assert res.attrs == ds.attrs


def test_resample_drifter_mean():
    """The positions are averaged over a period centered on each time"""
    from armoor.comp.output import _resample_drifter

    lon = np.array([0.0, 1.0, 5.0, 3.0, 2.0, 1.0, 7.0])
    ds = xr.Dataset(
        {"lon": ("time", lon), "lat": ("time", lon)},
        coords={"time": pd.date_range("2026-07-03", periods=7, freq="1h")},
    )
    res = _resample_drifter(ds, "3h")
    assert list(res.time.values) == [np.datetime64("2026-07-03T03:00")]
    np.testing.assert_allclose(res.lon, lon[2:5].mean())


# No drifter data at the half hours: hourly comparison at 30min
@pytest.mark.parametrize(
    "freq,step,nt", [("3h", "3h", 9), ("90min", "90min", 17), ("30min", "1h", 25)]
)
def test_freq_other_than_drifter_time_step(tmp_path, freq, step, nt):
    """FREQ may differ from the drifter's own (hourly) time step, and from the
    simulation's one"""
    path = run_comp_drifter(tmp_path, tbound="2026-07-03,2026-07-06", period="1d", freq=freq)
    with xr.open_datatree(path) as dt:
        diff = dt["glo12"]["comp"]["diff"].to_dataset().load()

    step = pd.to_timedelta(step) / pd.to_timedelta("1D")
    np.testing.assert_allclose(diff["time"], np.arange(nt) * step)
    assert bool(diff["distance"].notnull().all())
    assert bool(diff["direction"].notnull().all())
    # Released on the drifter track, up to the single precision of parcels
    assert diff["distance"].values[0] < 1
    assert (np.diff(diff["distance"].values[: nt // 2]) > 0).all()
