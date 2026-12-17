"""End-to-end test for the comp_mooring pipeline: the two real mooring
station samples against the real cmems_glo12 model sample, driven through
armoor.cli.main.main_comp like test_comp_hydrosection.py."""
import pandas as pd
import pytest
import xarray as xr

from armoor import ROOTDIR
from armoor.data.open_decode import register_cf

SAMPLES_DIR = ROOTDIR + "/_samples"

STATIONS = {"mooring_6200029": "1.0", "mooring_6200163": "0.5"}


@pytest.fixture(scope="module", autouse=True)
def register_and_reset_cf():
    import xoa.meta as xmeta
    register_cf()
    yield
    xmeta.reset_cache(memory=True)


@pytest.fixture(scope="module")
def comp_mooring_run(tmp_path_factory):
    """Run the real comp_mooring load->coloc->output pipeline once (both
    real mooring stations, 6200029 and 6200163 -- each gets its own
    ref_name output directory) and return the output root."""
    from armoor.cli.io import StageRequest
    from armoor.cli.main import main_comp, _init_heavy
    _init_heavy()

    tmp_path = tmp_path_factory.mktemp("comp_mooring_run")
    cfgfile = tmp_path / "comp_mooring.cfg"
    cfgfile.write_text(f"""
[data]
    [[glo12]]
    name=glo12
    path="{SAMPLES_DIR}/cmems_glo12_[temp,sal].nc"
    fmt=cmems_model
    [[mooring]]
    name=mooring
    path={SAMPLES_DIR}/*_TS_MO_*.nc
    fmt=cmems_insitu
    platform=mooring
    ref=True
[outputs]
    fmt=png
    [[timeseries]]
    otype=timeseries
    [[spectrum]]
    otype=spectrum
    segment=4D
""")

    metafile = tmp_path / "metazones.cfg"
    metafile.write_text("""
[moorzone]
    name=moorzone
    tbound=2026-06-15,2026-07-08
    polygon=(45.0,-14.0),(49,-14),(49,-7.0),(45,-7.0)
    [[trange_seq]]
        tfreq=1d
        tref=reference
""")

    import os
    cwd = os.getcwd()
    os.chdir(tmp_path)
    try:
        main_comp(
            cfgfile=cfgfile,
            metafile=metafile,
            metazones=["moorzone"],
            func_comp="comp_mooring",
            jsonfile=tmp_path / "out.json",
            request=StageRequest(("load", "coloc", "output"), nworkers=1),
            comp_args={"radius": 20.0, "qc": None, "tbound": None},
        )
        output_root = tmp_path / "comp_mooring" / "output" / "moorzone"
        assert output_root.is_dir(), f"expected output not found: {output_root}"
        return output_root
    finally:
        os.chdir(cwd)


def _zarr(output_root, station):
    return output_root / station / "timeseries" / STATIONS[station] / "all.zarr"


def test_pipeline_produces_one_output_per_station(comp_mooring_run):
    """Each real mooring station is a distinct fixed platform -- the
    pipeline must not merge them, unlike comp_argo's moving-profile
    concatenation into a single ref_name."""
    for station in STATIONS:
        assert _zarr(comp_mooring_run, station).exists()


def test_pipeline_bias_finite_temp_only(comp_mooring_run):
    """Neither real mooring sample carries salinity, so only "temp" (not
    ptemp/sal/pdens/sndspeed) can be compared; its bias must be finite."""
    for station in STATIONS:
        dt = xr.open_datatree(_zarr(comp_mooring_run, station))
        model = dt["glo12"]
        assert set(model["ref"]["data"].to_dataset().data_vars) == {"temp"}
        bias = model["comp"]["bias"].to_dataset()["temp"]
        assert bool(bias.notnull().all())
        dt.close()


def test_timeseries_plot_renders(comp_mooring_run):
    """PlotComp.timeseries() must render one stats PNG per station,
    suffixed with that station's own single retained depth level."""
    from pathlib import Path

    from armoor.comp.plot import PlotComp

    for station, vlevel in STATIONS.items():
        pc = PlotComp(str(_zarr(comp_mooring_run, station)), "comp_mooring", "moorzone")
        pc.call("timeseries")
        pc.clean()

        assert len(pc.saved_files) == 1
        f = Path(pc.saved_files[0])
        assert f.name == f"timeseries_stats_temp_{vlevel}.png"
        assert f.stat().st_size > 0


#: Daily intervals of trange_seq with data, per station: 6200029 starts at
#: 2026-06-21T23:00, so its first interval has a single sample and no
#: spectrum, and the data of 6200163 after tbound are not ranged
DAYS = {
    "mooring_6200029": [f"2026-06-{day:02d}" for day in range(22, 31)],
    "mooring_6200163": [f"2026-07-{day:02d}" for day in range(1, 8)],
}


def _interval(day):
    """trange_seq interval of a day, as in the output paths"""
    start = pd.Timestamp(day)
    return f"{start:%Y-%m-%dT%H:%M:%S}_{start + pd.Timedelta('1D'):%Y-%m-%dT%H:%M:%S}"


def _spectrum_zarr(output_root, station, day):
    return output_root / station / "spectrum" / f"{_interval(day)}_{STATIONS[station]}" / "all.zarr"


def test_spectrum_outputs_per_interval(comp_mooring_run):
    """One spectrum per time interval and depth, but for the interval with a
    single sample."""
    for station, vlevel in STATIONS.items():
        otype_dir = comp_mooring_run / station / "spectrum"
        assert {p.name for p in otype_dir.iterdir()} == {
            f"{_interval(day)}_{vlevel}" for day in DAYS[station]
        }


@pytest.mark.parametrize("station", STATIONS)
def test_spectrum_output(comp_mooring_run, station):
    """The spectrum output holds the frequency spectra of the common
    variable (temp) of both sides over the interval, their slopes, band
    variances and their comparison, but not the raw data. The 4-day Welch
    segments are shortened to the 1-day interval."""
    pytest.importorskip("xoa.spectral")
    day = DAYS[station][3]
    dt = xr.open_datatree(_spectrum_zarr(comp_mooring_run, station, day))
    model = dt["glo12"]
    assert set(model["ref"].children) == {"spectrum", "slope", "band_variance"}
    assert set(model["comp"].children) == {"ratio", "band_ratio", "slope_diff"}
    spec = model["ref"]["spectrum"].to_dataset()
    assert set(spec.data_vars) == {"temp"}
    assert spec.attrs["trange"] == f"[{_interval(day)}["
    assert spec.frequency.attrs["units"] == "cpd"
    assert float(spec.frequency[0]) == pytest.approx(1)  # 1-day interval
    assert bool((spec["temp"] > 0).all())
    ratio = model["comp"]["band_ratio"].to_dataset()["temp"]
    # No subtidal frequency within a day
    assert bool(ratio.sel(band="subtidal").isnull().all())
    assert bool(ratio.sel(band=["diurnal", "semidiurnal", "high"]).notnull().all())
    dt.close()


@pytest.mark.parametrize("station", STATIONS)
def test_spectrum_plot_renders(comp_mooring_run, station):
    """PlotComp.spectrum() renders one PNG per interval, depth and variable."""
    pytest.importorskip("xoa.spectral")
    from pathlib import Path

    from armoor.comp.plot import PlotComp
    from armoor.plot import format_time_label

    day = DAYS[station][0]
    pc = PlotComp(str(_spectrum_zarr(comp_mooring_run, station, day)), "comp_mooring", "moorzone")
    pc.call("spectrum")
    pc.clean()

    assert len(pc.saved_files) == 1
    f = Path(pc.saved_files[0])
    _, t_name = format_time_label({"trange": f"[{_interval(day)}["})
    assert f.name == f"spectrum_temp{t_name}_{STATIONS[station]}.png"
    assert f.stat().st_size > 0
