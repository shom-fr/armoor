"""Unit tests for the spectral comparison (armoor.comp.spectra) and its
wiring into the comparison types (Comparison.compute_spectra, OutputSpec
``spectra``). The analysis itself is tested in test_spectra."""

import numpy as np
import pytest
import xarray as xr

pytest.importorskip("xoa.spectral")

from xoa.exceptions import XoaError

from armoor import ArmoorError
from armoor.comp.comparison import get_comparison
from armoor.comp.spectra import SpectralComp
from armoor.output_spec import OutputSpec
from armoor.spectra import FrequencySpectra, Spectra, WavenumberSpectra

from .spectral_data import mooring, power_law_ssh


@pytest.fixture
def ssh_pair():
    ref = power_law_ssh(-11 / 3, smooth=100).assign_attrs(data_name="alti")
    prod = power_law_ssh(-11 / 3, seed=1).assign_attrs(data_name="model")
    return prod, ref


# --- SpectralComp ------------------------------------------------------------


def test_abstract_spectrum():
    ds = mooring(1.0)
    with pytest.raises(NotImplementedError):
        SpectralComp(Spectra(), ds, ds).compute()


def test_wavenumber_trees(ssh_pair):
    prod, ref = ssh_pair
    dtprod, dtref, dtcomps = SpectralComp(WavenumberSpectra(), prod, ref).compute()
    for tree in (dtprod, dtref):
        assert set(tree.children) == {"spectrum", "slope", "band_variance"}
    assert set(dtcomps.children) == {"ratio", "band_ratio", "slope_diff"}

    spec = dtref["spectrum"].to_dataset()
    assert spec["ssh"].dims == ("wavenumber",)  # averaged over time
    assert spec.wavenumber.attrs["units"] == "cpkm"
    assert spec.attrs["data_name"] == "alti"
    assert spec["ssh"].attrs["units"] == "m2 cpkm-1"
    assert spec.lon.dims == ("y", "x")  # kept for the minimap

    bands = dtref["band_variance"].to_dataset()
    assert list(bands.band.values) == list(WavenumberSpectra.bands)

    slope = dtref["slope"].to_dataset()
    assert slope["ssh"].attrs["kmin"] == pytest.approx(1 / 300)
    diff = dtcomps["slope_diff"].to_dataset()["ssh"]
    expected = dtprod["slope"].to_dataset()["ssh"] - slope["ssh"]
    np.testing.assert_allclose(diff, expected)


def test_wavenumber_smoothed_reference(ssh_pair):
    """The smoothed reference has less small scale energy than the product."""
    prod, ref = ssh_pair
    _, _, dtcomps = SpectralComp(WavenumberSpectra(), prod, ref).compute()
    band_ratio = dtcomps["band_ratio"].to_dataset()["ssh"]
    assert float(band_ratio.sel(band="small")) > 5
    assert 0.5 < float(band_ratio.sel(band="large")) < 2


def test_wavenumber_slope():
    ds = power_law_ssh(-5, nt=4, ny=128, nx=128)
    comp = SpectralComp(WavenumberSpectra(slope_range=(1 / 150, 1 / 20)), ds, ds)
    _, dtref, _ = comp.compute()
    assert float(dtref["slope"].to_dataset()["ssh"]) == pytest.approx(-5, abs=0.3)


def test_variables_selection_and_members(ssh_pair):
    """Only the common variables with the spectral dims are kept, restricted to
    the variables of the analysis, and the product members are kept until
    their spectra are averaged."""
    prod, ref = ssh_pair
    ref = ref.assign(ke_geos=ref.ssh**2, flag=("time", [1, 2, 3]))
    prod = xr.concat([prod, prod + 0.01], "member").assign(ke_geos=prod.ssh**2)
    comp = SpectralComp(WavenumberSpectra(variables=["ssh"]), prod, ref)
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
    _, _, dtcomps = SpectralComp(FrequencySpectra(segment="10D"), prod, ref).compute()
    ratio = dtcomps["band_ratio"].to_dataset().temp.sel(band="semidiurnal")
    # Spectrum of the average: the four tides cancel out
    assert float(ratio.squeeze()) == pytest.approx(1, rel=0.1)
    _, _, dtmean = SpectralComp(
        FrequencySpectra(segment="10D"), prod.mean("member", keep_attrs=True), ref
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
    comp = SpectralComp(WavenumberSpectra(), prod, ref)
    assert bool(comp.dsprod.ssh[:, :, :10, :10].isnull().all())
    assert bool(comp.dsref.ssh[:, -5:, -5:].isnull().all())
    assert bool(comp.dsref.ssh[:, 20:25, 20:25].notnull().all())


def test_common_mask(ssh_pair):
    prod, ref = ssh_pair
    ref = ref.copy(deep=True)
    ref["ssh"][:, :10, :10] = np.nan
    comp = SpectralComp(WavenumberSpectra(), prod, ref)
    assert bool(comp.dsprod.ssh[:, :10, :10].isnull().all())


def test_no_common_variable(ssh_pair):
    prod, ref = ssh_pair
    with pytest.raises(ArmoorError, match="No common variable"):
        SpectralComp(WavenumberSpectra(), prod.rename(ssh="other"), ref).compute()


def test_frequency_band_ratio():
    """The ratio of the semidiurnal variances is that of the squared M2 amplitudes."""
    prod, ref = mooring(0.5, seed=1, name="model"), mooring(1.0)
    _, dtref, dtcomps = SpectralComp(FrequencySpectra(segment="10D"), prod, ref).compute()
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
    _, dtref, _ = SpectralComp(FrequencySpectra(), ds, ds).compute()
    assert float(dtref["spectrum"].to_dataset().frequency[0]) == pytest.approx(1 / 20)


def test_frequency_short_segment():
    ds = mooring(1.0)
    with pytest.raises(XoaError, match="two points"):
        SpectralComp(FrequencySpectra(segment="1h"), ds, ds).compute()


# --- Comparison and OutputSpec ----------------------------------------------


@pytest.mark.parametrize(
    "func_comp, spectral_dim", [("comp_alti", "wavenumber"), ("comp_mooring", "frequency")]
)
def test_spectrum_otype(func_comp, spectral_dim):
    spec = get_comparison(func_comp).outputs_params["spectrum"]
    assert spec.spectra == spectral_dim
    assert "time" in spec.split_by  # one spectrum per time interval
    assert spec.concat_along == ("time",)
    assert not spec.stats_over


def test_spectrum_otype_tfreq():
    """A time step (tfreq) has a wavenumber spectrum, not a frequency one."""
    assert (
        get_comparison("comp_alti").outputs_params["spectrum"].check_mparams({"tfreq": "1D"})
        is None
    )
    assert get_comparison("comp_mooring").outputs_params["spectrum"].check_mparams({"tfreq": "1D"})


def test_compute_spectra_too_short():
    """No spectra for a time interval with a single sample."""
    ds = mooring(1.0).isel(time=[0])
    assert get_comparison("comp_mooring").compute_spectra(ds, ds, "frequency") is None


def test_compute_spectra_variables(ssh_pair):
    """comp_alti only compares the spectra of the sea surface height."""
    prod, ref = ssh_pair
    prod, ref = prod.assign(sla=prod.ssh, ke=prod.ssh), ref.assign(sla=ref.ssh, ke=ref.ssh)
    _, dtref, _ = get_comparison("comp_alti").compute_spectra(prod, ref, "wavenumber")
    assert set(dtref["spectrum"].to_dataset().data_vars) == {"ssh", "sla"}


def test_compute_spectra_options():
    """The output options of the spectral class (segment) are passed to it,
    the other ones are ignored."""
    prod, ref = mooring(0.5, seed=1), mooring(1.0)
    oparams = {"otype": "spectrum", "segment": "5D", "variables": None}
    comparison = get_comparison("comp_mooring")
    _, dtref, _ = comparison.compute_spectra(prod, ref, "frequency", oparams)
    assert float(dtref["spectrum"].to_dataset().frequency[0]) == pytest.approx(0.2)


@pytest.mark.parametrize(
    "kwargs", [{"stats_over": ("time",)}, {"per_profile": True}, {"keep_unmerged": True}]
)
def test_output_spec_spectra_conflicts(kwargs):
    with pytest.raises(ValueError, match="Spectra"):
        OutputSpec(spectra="frequency", **kwargs)


def test_output_spec_spectra_unknown():
    with pytest.raises(ValueError, match="No spectra along 'time'"):
        OutputSpec(spectra="time")


def test_output_spec_spectra_data_key():
    """A spectral output never shares its data with a statistical one."""
    spec = OutputSpec(concat_along=("time",), member_mean_only=True)
    assert (
        spec.data_key()
        != OutputSpec(concat_along=("time",), member_mean_only=True, spectra="frequency").data_key()
    )
