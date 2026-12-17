"""Unit tests for the spectral analysis of a dataset (armoor.spectra), shared
by armoor-data and armoor-comp."""

import numpy as np
import pytest
import xarray as xr

pytest.importorskip("xoa.spectral")

from armoor import ArmoorError
from armoor.spectra import (
    NODES,
    FrequencySpectra,
    Spectra,
    WavenumberSpectra,
    get_spectra,
    read_spectra,
)

from .spectral_data import mooring, power_law_ssh


def test_wavenumber_compute():
    ds = power_law_ssh(-11 / 3).assign_attrs(data_name="model")
    out = WavenumberSpectra().compute(ds)
    assert set(out) == set(NODES)
    spec = out["spectrum"]
    assert spec["ssh"].dims == ("wavenumber",)  # averaged over time
    assert spec.attrs["data_name"] == "model"
    assert spec.lon.dims == ("y", "x")  # kept for the minimap
    assert list(out["band_variance"].band.values) == list(WavenumberSpectra.bands)
    assert out["slope"]["ssh"].attrs["kmin"] == pytest.approx(1 / 300)


def test_frequency_compute():
    out = FrequencySpectra(segment="10D").compute(mooring(1.0))
    assert out["spectrum"]["temp"].dims == ("frequency", "z")
    assert float(out["spectrum"].frequency[0]) == pytest.approx(0.1)
    variance = out["band_variance"]["temp"].sel(band="semidiurnal")
    assert float(variance.squeeze()) == pytest.approx(0.5, rel=0.1)


def test_select():
    """The variables with the spectral dims, never the depth, restricted to the
    variables of the analysis and to those of the other datasets."""
    ds = power_law_ssh(-3)
    ds = ds.assign(sla=ds.ssh, flag=("time", [1, 2, 3]), depth=(("y", "x"), np.ones(ds.lon.shape)))
    assert WavenumberSpectra().select(ds) == ["ssh", "sla"]
    assert WavenumberSpectra(variables=["sla", "flag"]).select(ds) == ["sla"]
    assert WavenumberSpectra().select(ds, ds[["sla"]]) == ["sla"]
    assert FrequencySpectra().select(ds) == ["ssh", "sla", "flag"]


def test_no_variable():
    with pytest.raises(ArmoorError, match="No variable with the dimensions"):
        WavenumberSpectra().compute(mooring(1.0))


def test_abstract_spectrum():
    with pytest.raises(NotImplementedError):
        Spectra().compute(mooring(1.0))


def test_members_averaged():
    """The spectra of the members are averaged, with their location."""
    ds = mooring(1.0)
    ds = xr.concat([ds, ds.assign_coords(lon=-4.0)], "member", coords=["lon"])
    out = FrequencySpectra(segment="10D").compute(ds)
    for dso in out.values():
        assert "member" not in dso.dims
    assert float(out["spectrum"].lon) == pytest.approx(-4.5)


@pytest.mark.parametrize(
    "spectral_dim, cls", [("wavenumber", WavenumberSpectra), ("frequency", FrequencySpectra)]
)
def test_get_spectra(spectral_dim, cls):
    spectra = get_spectra(spectral_dim, variables=["ssh"])
    assert type(spectra) is cls
    assert spectra.variables == ("ssh",)


def test_get_spectra_options():
    """The options of the output (segment) are passed, the others ignored."""
    oparams = {"otype": "frequency_spectrum", "segment": "5D", "nstd": 2.5}
    assert get_spectra("frequency", oparams).segment == "5D"
    assert get_spectra("frequency", {"segment": None}).segment is None
    assert not hasattr(get_spectra("wavenumber", oparams), "segment")


def test_get_spectra_unknown():
    with pytest.raises(ArmoorError, match="No spectra along 'time'"):
        get_spectra("time")


def test_read_spectra():
    out = FrequencySpectra(segment="10D").compute(mooring(1.0))
    tree = xr.DataTree.from_dict(out)
    read = read_spectra(tree)
    assert set(read) == set(NODES)
    xr.testing.assert_identical(read["spectrum"], out["spectrum"])


def _levels(amps, masked=()):
    """Mooring temperatures at several levels, NaN at the `masked` ones,
    like those outside a vertical interval"""
    ds = xr.concat(
        [mooring(amp, seed=i) for i, amp in enumerate(amps)],
        "z",
        data_vars="all",
        coords="different",
        compat="equals",
        join="override",
    )
    ds["depth"] = ("z", np.arange(len(amps)) * 10.0)
    for iz in masked:
        ds["temp"][:, iz] = np.nan
    return ds.assign_attrs(vrange="0-20")


def test_vertical_interval_averaged():
    """The spectra of the levels of a vertical interval are averaged, those of
    the levels masked outside it ignored."""
    out = FrequencySpectra(segment="10D").compute(_levels([1.0, 0.5, 2.0], masked=[2]))
    for dso in out.values():
        assert "z" not in dso.dims
    variance = float(out["band_variance"]["temp"].sel(band="semidiurnal"))
    assert variance == pytest.approx((0.5 + 0.125) / 2, rel=0.1)


def test_vertical_interval_wavenumber():
    ds = power_law_ssh(-3, nt=2)
    ds = xr.concat([ds, ds.where(False)], "z").assign_attrs(vrange="0-20")
    out = WavenumberSpectra().compute(ds)
    xr.testing.assert_allclose(
        out["spectrum"]["ssh"], WavenumberSpectra().compute(ds.isel(z=0))["spectrum"]["ssh"]
    )


def test_single_level_kept():
    """A single level (vlevel) is not averaged: it is kept."""
    out = FrequencySpectra(segment="10D").compute(mooring(1.0))
    assert out["spectrum"]["temp"].dims == ("frequency", "z")


def test_check():
    """A time interval with a single sample has no frequency spectrum."""
    ds = mooring(1.0)
    assert FrequencySpectra().check(ds) is None
    assert FrequencySpectra().check(ds.isel(time=[0])) == "1 point(s) along time"
    assert WavenumberSpectra().check(power_law_ssh(-3).isel(x=[0])) == "1 point(s) along x"
