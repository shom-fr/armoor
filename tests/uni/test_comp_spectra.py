"""Unit tests for the spectral comparison (armoor.comp.spectra) and its
wiring into the comparison types (Comparison.compute_spectra, OutputSpec
``spectra``)."""

import numpy as np
import pandas as pd
import pytest
import xarray as xr

pytest.importorskip("xoa.spectral")

from armoor import ArmoorError
from armoor.comp.comparison import get_comparison
from armoor.comp.spectra import (
    FrequencySpectralComp,
    SpectralComp,
    WavenumberSpectralComp,
)
from armoor.output_spec import OutputSpec


def power_law_ssh(slope, nt=3, ny=64, nx=72, seed=0, smooth=None):
    """SSH on a 1/20° grid whose isotropic spectrum is ~ k**slope.

    `smooth` (km) applies a Gaussian low-pass filter, like the effective
    resolution of a gridded altimetry product.
    """
    rng = np.random.default_rng(seed)
    dx_km = 5.0
    ky = np.fft.fftfreq(ny, dx_km)
    kx = np.fft.fftfreq(nx, dx_km)
    kk = np.hypot(ky[:, None], kx[None, :])
    kk[0, 0] = np.inf
    amp = kk ** ((slope - 1) / 2)
    if smooth:
        amp = amp * np.exp(-((kk * smooth) ** 2))
    data = np.array(
        [np.real(np.fft.ifft2(amp * np.exp(2j * np.pi * rng.random((ny, nx))))) for _ in range(nt)]
    )
    data = 0.1 * data / data.std()
    lat1d = 45 + np.arange(ny) * dx_km / 111.2
    lon1d = -10 + np.arange(nx) * dx_km / (111.2 * np.cos(np.radians(45)))
    lon, lat = np.meshgrid(lon1d, lat1d)
    return xr.Dataset(
        {"ssh": (("time", "y", "x"), data, {"units": "m"})},
        coords={
            "time": pd.date_range("2024-01-01", periods=nt, freq="D"),
            "lon": (("y", "x"), lon, {"standard_name": "longitude", "units": "degrees_east"}),
            "lat": (("y", "x"), lat, {"standard_name": "latitude", "units": "degrees_north"}),
        },
    )


def mooring(amp_m2, ndays=40, seed=0, name="mooring"):
    """Hourly temperature at one depth with an M2 tide of amplitude `amp_m2`."""
    rng = np.random.default_rng(seed)
    time = pd.date_range("2024-01-01", periods=24 * ndays, freq="h")
    hours = np.arange(time.size)
    temp = (
        14 + amp_m2 * np.cos(2 * np.pi * hours / 12.4206) + 0.01 * rng.standard_normal(hours.size)
    )
    return xr.Dataset(
        {"temp": (("time", "z"), temp[:, None], {"units": "degrees_C"})},
        coords={"time": time, "depth": ("z", [10.0]), "lon": -5.0, "lat": 47.0},
        attrs={"data_name": name, "vlevel": 10.0},
    )


@pytest.fixture
def ssh_pair():
    ref = power_law_ssh(-11 / 3, smooth=100).assign_attrs(data_name="alti")
    prod = power_law_ssh(-11 / 3, seed=1).assign_attrs(data_name="model")
    return prod, ref


# --- SpectralComp ------------------------------------------------------------


def test_abstract_spectrum():
    ds = mooring(1.0)
    with pytest.raises(NotImplementedError):
        SpectralComp(ds, ds).compute()


def test_wavenumber_trees(ssh_pair):
    prod, ref = ssh_pair
    dtprod, dtref, dtcomps = WavenumberSpectralComp(prod, ref).compute()
    for tree in (dtprod, dtref):
        assert set(tree.children) == {"spectrum", "slope", "band_variance"}
    assert set(dtcomps.children) == {"ratio", "band_ratio", "slope_diff"}

    spec = dtref["spectrum"].to_dataset()
    assert spec["ssh"].dims == ("wavenumber",)  # averaged over time
    assert spec.wavenumber.attrs["units"] == "cpkm"
    assert spec.attrs["data_name"] == "alti"
    assert spec["ssh"].attrs["data_units"] == "m"
    assert spec.lon.dims == ("y", "x")  # kept for the minimap

    bands = dtref["band_variance"].to_dataset()
    assert list(bands.band.values) == list(WavenumberSpectralComp.bands)

    slope = dtref["slope"].to_dataset()
    assert slope.attrs["slope_min"] == pytest.approx(1 / 300)
    diff = dtcomps["slope_diff"].to_dataset()["ssh"]
    expected = dtprod["slope"].to_dataset()["ssh"] - slope["ssh"]
    np.testing.assert_allclose(diff, expected)


def test_wavenumber_smoothed_reference(ssh_pair):
    """The smoothed reference has less small scale energy than the product."""
    prod, ref = ssh_pair
    _, _, dtcomps = WavenumberSpectralComp(prod, ref).compute()
    band_ratio = dtcomps["band_ratio"].to_dataset()["ssh"]
    assert float(band_ratio.sel(band="small")) > 5
    assert 0.5 < float(band_ratio.sel(band="large")) < 2


def test_wavenumber_slope():
    ds = power_law_ssh(-5, nt=4, ny=128, nx=128)
    comp = WavenumberSpectralComp(ds, ds, slope_range=(1 / 150, 1 / 20))
    _, dtref, _ = comp.compute()
    assert float(dtref["slope"].to_dataset()["ssh"]) == pytest.approx(-5, abs=0.3)


def test_variables_selection_and_members(ssh_pair):
    """Only the variables of the class with the spectral dims are kept, and the
    product members are kept until their spectra are averaged."""
    prod, ref = ssh_pair
    ref = ref.assign(ke_geos=ref.ssh**2, flag=("time", [1, 2, 3]))
    prod = xr.concat([prod, prod + 0.01], "member").assign(ke_geos=prod.ssh**2)
    comp = WavenumberSpectralComp(prod, ref)
    assert set(comp.dsprod.data_vars) == set(comp.dsref.data_vars) == {"ssh"}
    assert comp.dsprod.sizes["member"] == 2
    dtprod, _, _ = comp.compute()
    for name in ("spectrum", "slope", "band_variance"):
        assert "member" not in dtprod[name].to_dataset().dims
    assert "member" not in dtprod["spectrum"].to_dataset().lon.dims


def test_average_of_member_spectra():
    """The spectra of the members are averaged: members with random phases
    keep their energy, which the spectrum of their average would lose."""
    members = [mooring(0.5, seed=seed) for seed in range(4)]
    # Random phases of the tide, like the points around a mooring
    hours = np.arange(members[0].sizes["time"])
    for i, ds in enumerate(members):
        ds["temp"][:, 0] = 14 + 0.5 * np.cos(2 * np.pi * hours / 12.4206 + i * np.pi / 2)
    prod = xr.concat(members, "member", coords="minimal").assign_attrs(data_name="model")
    ref = mooring(0.5, name="ref")
    _, _, dtcomps = FrequencySpectralComp(prod, ref, segment="10D").compute()
    ratio = dtcomps["band_ratio"].to_dataset().temp.sel(band="semidiurnal")
    # Spectrum of the average: the four tides cancel out
    assert float(ratio.squeeze()) == pytest.approx(1, rel=0.1)
    _, _, dtmean = FrequencySpectralComp(
        prod.mean("member", keep_attrs=True), ref, segment="10D"
    ).compute()
    assert float(dtmean["band_ratio"].to_dataset().temp.sel(band="semidiurnal").squeeze()) < 0.01


def test_common_mask_members(ssh_pair):
    """Each member is masked where the reference is missing, the reference
    where all the members are missing."""
    prod, ref = ssh_pair
    prod = xr.concat([prod, prod], "member").copy(deep=True)
    ref = ref.copy(deep=True)
    ref["ssh"][:, :10, :10] = np.nan
    prod["ssh"][:, :, -5:, -5:] = np.nan
    prod["ssh"][0, :, 20:25, 20:25] = np.nan
    comp = WavenumberSpectralComp(prod, ref)
    assert bool(comp.dsprod.ssh[:, :, :10, :10].isnull().all())
    assert bool(comp.dsref.ssh[:, -5:, -5:].isnull().all())
    assert bool(comp.dsref.ssh[:, 20:25, 20:25].notnull().all())


def test_common_mask(ssh_pair):
    prod, ref = ssh_pair
    ref = ref.copy(deep=True)
    ref["ssh"][:, :10, :10] = np.nan
    comp = WavenumberSpectralComp(prod, ref)
    assert bool(comp.dsprod.ssh[:, :10, :10].isnull().all())


def test_no_common_variable(ssh_pair):
    prod, ref = ssh_pair
    with pytest.raises(ArmoorError, match="No common variable"):
        WavenumberSpectralComp(prod.rename(ssh="other"), ref).compute()


def test_frequency_band_ratio():
    """The ratio of the semidiurnal variances is that of the squared M2 amplitudes."""
    prod, ref = mooring(0.5, seed=1, name="model"), mooring(1.0)
    _, dtref, dtcomps = FrequencySpectralComp(prod, ref, segment="10D").compute()
    spec = dtref["spectrum"].to_dataset()
    assert spec["temp"].dims == ("frequency", "z")
    assert spec.frequency.attrs["units"] == "cpd"
    assert float(spec.frequency[0]) == pytest.approx(0.1)  # 10-day segments
    assert spec.attrs["vlevel"] == 10.0
    ratio = dtcomps["band_ratio"].to_dataset()["temp"].sel(band="semidiurnal")
    assert float(ratio.squeeze()) == pytest.approx(0.25, rel=0.1)
    variance = dtref["band_variance"].to_dataset()["temp"].sel(band="semidiurnal")
    assert float(variance.squeeze()) == pytest.approx(0.5, rel=0.1)


def test_frequency_whole_series():
    ds = mooring(1.0, ndays=20)
    _, dtref, _ = FrequencySpectralComp(ds, ds).compute()
    assert float(dtref["spectrum"].to_dataset().frequency[0]) == pytest.approx(1 / 20)


def test_frequency_short_segment():
    ds = mooring(1.0)
    with pytest.raises(ArmoorError, match="shorter than two time steps"):
        FrequencySpectralComp(ds, ds, segment="1h").compute()


# --- Comparison and OutputSpec ----------------------------------------------


@pytest.mark.parametrize(
    "func_comp, spectral_comp",
    [("comp_alti", WavenumberSpectralComp), ("comp_mooring", FrequencySpectralComp)],
)
def test_spectrum_otype(func_comp, spectral_comp):
    comparison = get_comparison(func_comp)
    assert comparison.spectral_comp is spectral_comp
    spec = comparison.outputs_params["spectrum"]
    assert spec.spectra
    assert spec.concat_along == ("time",)
    assert not spec.stats_over


def test_compute_spectra_options():
    """The output options of the spectral class (segment) are passed to it,
    the other ones are ignored."""
    prod, ref = mooring(0.5, seed=1), mooring(1.0)
    oparams = {"otype": "spectrum", "segment": "5D", "variables": None}
    _, dtref, _ = get_comparison("comp_mooring").compute_spectra(prod, ref, oparams)
    assert float(dtref["spectrum"].to_dataset().frequency[0]) == pytest.approx(0.2)


def test_compute_spectra_unsupported():
    ds = mooring(1.0)
    with pytest.raises(ArmoorError, match="No spectral comparison"):
        get_comparison("comp_sst").compute_spectra(ds, ds)


@pytest.mark.parametrize(
    "kwargs", [{"stats_over": ("time",)}, {"per_profile": True}, {"keep_unmerged": True}]
)
def test_output_spec_spectra_conflicts(kwargs):
    with pytest.raises(ValueError, match="Spectra"):
        OutputSpec(spectra=True, **kwargs)


def test_output_spec_spectra_data_key():
    """A spectral output never shares its data with a statistical one."""
    spec = OutputSpec(concat_along=("time",), member_mean_only=True)
    assert (
        spec.data_key()
        != OutputSpec(concat_along=("time",), member_mean_only=True, spectra=True).data_key()
    )


@pytest.mark.parametrize(
    "units, label",
    [
        ("degrees_celsius", "Power spectral density [°C² / cpd]"),
        ("m s-1", "Power spectral density [(m s-1)² / cpd]"),
        (None, "Power spectral density"),
    ],
)
def test_psd_label(units, label):
    """The label avoids the superscript minus, which the fonts lack."""
    from armoor.comp.plot import _psd_label

    attrs = {"data_units": units} if units else {}
    assert _psd_label(xr.DataArray([1.0], attrs=attrs), "cpd") == label
