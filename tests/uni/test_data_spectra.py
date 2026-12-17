"""Unit tests for the spectral outputs of armoor-data: the
"wavenumber_spectrum" and "frequency_spectrum" otypes, from the files of a
group to their figures (see armoor.spectra)."""

import pytest
import xarray as xr

pytest.importorskip("xoa.spectral")

from armoor.data.datatype import DataEddies, DataMeteo, DataOceanModel, get_data_type
from armoor.data.output import OutputProcessor
from armoor.data.plot import get_plotter
from armoor.spectra import NODES

from .spectral_data import mooring, power_law_ssh


def _write_files(tmp_path, ds, nfiles=2):
    """Split `ds` along time into netcdf files, like the outputs of the load."""
    ds = ds.assign_attrs(data_name="model", data_type="ocean_model")
    size = ds.sizes["time"] // nfiles
    paths = []
    for i in range(nfiles):
        path = tmp_path / f"in{i}.nc"
        ds.isel(time=slice(i * size, (i + 1) * size)).to_netcdf(path)
        paths.append(path)
    return paths


def _process(tmp_path, monkeypatch, ds, otype, nfiles=2, **oparams):
    """Run the output of the files of `ds` and return its zarr."""
    monkeypatch.chdir(tmp_path)
    files = _write_files(tmp_path, ds, nfiles)
    spec = DataOceanModel.outputs_params[otype]
    return OutputProcessor()._process_sorted_group(
        files,
        spec,
        {},
        {"otype": otype, **oparams},
        "mz1",
        otype,
        "all",
        "model",
        data_type=DataOceanModel(),
    )


@pytest.mark.parametrize(
    "otype, spectral_dim",
    [("wavenumber_spectrum", "wavenumber"), ("frequency_spectrum", "frequency")],
)
def test_otypes(otype, spectral_dim):
    spec = DataOceanModel.outputs_params[otype]
    assert spec.spectra == spectral_dim
    assert spec.concat_along == ("time",)
    assert spec.split_by == ("time", "z")  # one spectrum per time interval and level
    assert not spec.stats_over


def test_frequency_spectrum_no_tfreq():
    """A time step (tfreq) has a wavenumber spectrum, not a frequency one."""
    assert (
        DataOceanModel.outputs_params["wavenumber_spectrum"].check_mparams({"tfreq": "1D"}) is None
    )
    assert DataOceanModel.outputs_params["frequency_spectrum"].check_mparams({"tfreq": "1D"})


def test_otypes_per_data_type():
    """Ocean-model-shaped sources have the spectra, not the eddies nor the meteo."""
    for fmt in ("hycom", "cmems_sst_l4", "cmems_alti_duacs", "woa18"):
        assert "wavenumber_spectrum" in get_data_type(fmt).outputs_params
    assert "frequency_spectrum" not in DataMeteo.outputs_params
    assert "frequency_spectrum" not in DataEddies.outputs_params


def test_wavenumber_spectrum_needs_a_grid():
    spec = DataOceanModel.outputs_params["wavenumber_spectrum"]
    assert spec.check_mparams({"cloud": {}})
    assert spec.check_mparams({"section": {}})
    assert spec.check_mparams({}) is None
    assert DataOceanModel.outputs_params["frequency_spectrum"].check_mparams({"cloud": {}}) is None


def test_wavenumber_spectrum_output(tmp_path, monkeypatch):
    """The analysis of the maps combined over the files replaces them."""
    path = _process(tmp_path, monkeypatch, power_law_ssh(-11 / 3, nt=4), "wavenumber_spectrum")
    dt = xr.open_datatree(path)
    assert set(dt.children) == set(NODES)
    spec = dt["spectrum"].to_dataset()
    assert spec["ssh"].dims == ("wavenumber",)
    assert spec.attrs["data_name"] == "model"
    assert spec.attrs["data_type"] == "ocean_model"


def test_frequency_spectrum_output(tmp_path, monkeypatch):
    """The segment option is passed, and the spectra cover the whole series."""
    path = _process(tmp_path, monkeypatch, mooring(1.0), "frequency_spectrum", segment="10D")
    spec = xr.open_datatree(path)["spectrum"].to_dataset()
    assert spec["temp"].dims == ("frequency", "z")
    assert float(spec.frequency[0]) == pytest.approx(0.1)
    assert spec.attrs["segment"] == "10D"


@pytest.mark.parametrize(
    "otype, ds, figname",
    [
        ("wavenumber_spectrum", power_law_ssh(-3, nt=4), "wavenumber_spectrum_model_ssh.png"),
        ("frequency_spectrum", mooring(1.0), "frequency_spectrum_model_temp_10.0.png"),
    ],
)
def test_plot(tmp_path, monkeypatch, otype, ds, figname):
    """One figure per variable."""
    path = _process(tmp_path, monkeypatch, ds, otype)
    plotter = get_plotter(str(path), "mz1")
    try:
        plotter.call(otype)
    finally:
        plotter.clean()
    assert [p.split("/")[-1] for p in plotter.saved_files] == [figname]


def test_vertical_interval(tmp_path, monkeypatch):
    """The spectra of the levels of a vertical interval are averaged, and the
    interval is in the name of the figures."""
    ds = xr.concat([mooring(1.0), mooring(0.5, seed=1)], "z", data_vars="all", join="override")
    ds = ds.assign_coords(depth=("z", [5.0, 15.0])).assign_attrs(vrange="0-20")
    del ds.attrs["vlevel"]
    path = _process(tmp_path, monkeypatch, ds, "frequency_spectrum", segment="10D")
    spec = xr.open_datatree(path)["spectrum"].to_dataset()
    assert spec["temp"].dims == ("frequency",)
    plotter = get_plotter(str(path), "mz1")
    try:
        plotter.call("frequency_spectrum")
    finally:
        plotter.clean()
    assert [p.split("/")[-1] for p in plotter.saved_files] == [
        "frequency_spectrum_model_temp_0-20.png"
    ]


def test_time_interval(tmp_path, monkeypatch):
    """The time interval (trange_seq) is in the name of the figures."""
    ds = mooring(1.0).assign_attrs(trange="[2024-01-01T00:00:00_2024-01-11T00:00:00[")
    path = _process(tmp_path, monkeypatch, ds, "frequency_spectrum")
    plotter = get_plotter(str(path), "mz1")
    try:
        plotter.call("frequency_spectrum")
    finally:
        plotter.clean()
    name = plotter.saved_files[0].split("/")[-1]
    assert name.startswith("frequency_spectrum_model_temp_2024_01_01T00:00_2024_01_11T00:00")


def test_too_short_interval(tmp_path, monkeypatch):
    """A time interval with a single sample has no output."""
    path = _process(
        tmp_path, monkeypatch, mooring(1.0).isel(time=[0]), "frequency_spectrum", nfiles=1
    )
    assert path is None
