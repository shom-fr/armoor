import numpy as np
import pandas as pd
import xarray as xr
import pytest
from scipy.stats import gaussian_kde

from armoor.stats import diff, cdiff, mean, std, bias, rms, crms, corr, pdf


def _make_test_data():
    time = pd.date_range("2020-01-01", periods=4, freq="D")
    dsref = xr.Dataset(
        {"a": (["time"], np.array([1., 2., 3., 4.]))},
        coords={"time": time}
    )
    dsprod = xr.Dataset(
        {"a": (["time"], np.array([0.5, 2., 2.5, 5.]))},
        coords={"time": time}
    )
    return dsref, dsprod


def test_diff_basic():
    dsref, dsprod = _make_test_data()
    out = diff(dsref, dsprod)

    expected = np.array([0.5, 0.0, 0.5, -1.0])
    np.testing.assert_array_almost_equal(out["a"].values, expected)


def test_cdiff_centered():
    dsref, dsprod = _make_test_data()

    # manual centered computation
    ref_center = (np.array([1., 2., 3., 4.]) - 2.5)
    prod_center = (np.array([0.5, 2., 2.5, 5.]) - 2.5)
    expected = ref_center - prod_center

    out = cdiff(dsref, dsprod, dim="time")
    np.testing.assert_array_almost_equal(out["a"].values, expected)


def test_mean():
    dsref, _ = _make_test_data()
    out = mean(dsref, dim="time")

    assert np.isclose(out["a"].item(), 2.5)


def test_std():
    dsref, _ = _make_test_data()
    out = std(dsref, dim="time")

    # std of [1,2,3,4] (population)
    expected = np.std([1., 2., 3., 4.])
    assert np.isclose(out["a"].item(), expected)


def test_bias():
    dsref, dsprod = _make_test_data()
    # (0.5, 0, 0.5, -1) mean = 0
    out = bias(dsref, dsprod, dim="time")

    assert np.isclose(out["a"].item(), 0.0)


def test_rms():
    dsref, dsprod = _make_test_data()

    diffs = np.array([0.5, 0.0, 0.5, -1.0])
    expected = np.sqrt(np.mean(diffs**2))

    out = rms(dsref, dsprod, dim="time")
    assert np.isclose(out["a"].item(), expected)


def test_crms():
    dsref, dsprod = _make_test_data()

    ref_center = np.array([1., 2., 3., 4.]) - 2.5
    prod_center = np.array([0.5, 2., 2.5, 5.]) - 2.5
    cdiffs = ref_center - prod_center
    expected = np.sqrt(np.mean(cdiffs**2))

    out = crms(dsref, dsprod, dim="time")
    assert np.isclose(out["a"].item(), expected)


def test_corr():
    """Only the samples that are valid in both datasets are used, and the
    correlation is missing for a constant dataset."""
    dsref, dsprod = _make_test_data()
    expected = np.corrcoef(dsref.a.values[1:], dsprod.a.values[1:])[0, 1]
    dsprod["a"][0] = np.nan
    out = corr(dsprod, dsref, dim="time")
    assert np.isclose(out["a"].item(), expected)
    assert np.isnan(corr(dsprod * 0 + 1, dsref, dim="time")["a"].item())
    # Not enough samples that are valid in both datasets
    dsprod["a"][1] = np.nan
    assert np.isnan(corr(dsprod, dsref, dim="time")["a"].item())
    assert np.isfinite(corr(dsprod, dsref, dim="time", min_count=2)["a"].item())


def test_pdf():
    ds, _ = _make_test_data()
    out = pdf(ds, "a")["a_pdf"]

    arr = np.array([1., 2., 3., 4.])
    bins = np.linspace(0, max(arr), 100)
    kde = gaussian_kde(arr)
    expected = kde.pdf(bins)

    np.testing.assert_array_almost_equal(out, expected)


# ---------------------------------------------------------------------------
# Cell weights, weighted statistics and common mask
# ---------------------------------------------------------------------------

from armoor.stats import cell_weights, common_mask  # noqa: E402

DIMS = ["time", "z", "y", "x"]


def _grid(seed=0, nz=3, ny=4):
    rng = np.random.default_rng(seed)
    return xr.Dataset(
        {"ptemp": (DIMS, rng.random((4, nz, ny, 5)))},
        coords={
            "time": pd.date_range("2024-01-01", periods=4),
            "depth": ("z", [0.0, 10.0, 50.0][:nz]),
            "lat": ("y", np.linspace(45.0, 60.0, ny)),
            "lon": ("x", np.linspace(-10.0, -6.0, 5)),
        },
    )


def _manual_weights(ds):
    """dz * dx * dy computed by hand for `_grid`"""
    dz = xr.DataArray([10.0, 25.0, 40.0], dims="z")
    dy = np.deg2rad(5.0) * 6371e3
    dx = np.deg2rad(1.0) * 6371e3 * np.cos(np.deg2rad(ds.lat))
    return (dz * dx * dy).broadcast_like(ds.ptemp)


def test_cell_weights_grid():
    ds = _grid()
    w = cell_weights(ds, "ptemp", DIMS)
    assert set(w.dims) == {"z", "y", "x"}
    ratio = w / _manual_weights(ds).isel(time=0)
    np.testing.assert_allclose(ratio, float(ratio.mean()), rtol=1e-2)


def test_cell_weights_only_reduced_dims():
    w = cell_weights(_grid(), "ptemp", ["time", "z"])
    assert w.dims == ("z",)
    assert cell_weights(_grid(), "ptemp", ["time"]) is None


def test_cell_weights_depth_variable():
    """Depth as a data variable (reset upstream) is still used"""
    ds = _grid().reset_coords("depth")
    assert cell_weights(ds, "ptemp", ["z"]).dims == ("z",)


def test_cell_weights_single_level_not_weighted():
    w = cell_weights(_grid(nz=1), "ptemp", DIMS)
    assert "z" not in w.dims


def test_cell_weights_points_not_weighted():
    ds = xr.Dataset(
        {"sst": (["time", "obs"], np.ones((3, 6)))},
        coords={"lon": ("obs", np.arange(6.0)), "lat": ("obs", np.arange(6.0))},
    )
    assert cell_weights(ds, "sst", ["time", "obs"]) is None
    xr.testing.assert_allclose(mean(ds, ["time", "obs"], weighted=True), ds.mean(["time", "obs"]))


def test_weighted_mean_std():
    ds = _grid()
    ds["ptemp"][0, 0, 0, 0] = np.nan
    w = _manual_weights(ds).where(ds.ptemp.notnull())
    expected = (ds.ptemp * w).sum() / w.sum()
    np.testing.assert_allclose(mean(ds, DIMS, weighted=True).ptemp, expected, rtol=1e-3)
    var = (w * (ds.ptemp - expected) ** 2).sum() / w.sum()
    np.testing.assert_allclose(std(ds, DIMS, weighted=True).ptemp, np.sqrt(var), rtol=1e-3)


def test_unweighted_unchanged():
    ds = _grid()
    xr.testing.assert_identical(mean(ds, ["time", "z"]), ds.mean(dim=["time", "z"]))
    xr.testing.assert_identical(std(ds, ["time", "z"]), ds.std(dim=["time", "z"]))


def test_weighted_rms_corr():
    prod, ref = _grid(0), _grid(1)
    w = _manual_weights(prod)
    d2 = ((prod.ptemp - ref.ptemp) ** 2 * w).sum() / w.sum()
    np.testing.assert_allclose(rms(prod, ref, DIMS, weighted=True).ptemp, np.sqrt(d2), rtol=1e-3)
    np.testing.assert_allclose(
        corr(prod, ref, DIMS, weighted=True).ptemp,
        xr.corr(prod.ptemp, ref.ptemp, dim=DIMS, weights=w.isel(time=0)),
        rtol=1e-3,
    )


def test_weighted_lazy():
    prod, ref = _grid(0).chunk({"time": 1}), _grid(1).chunk({"time": 1})
    out = mean(prod, DIMS, weighted=True)
    assert out.ptemp.chunks is not None
    np.testing.assert_allclose(
        corr(prod, ref, DIMS, weighted=True).ptemp,
        corr(prod.load(), ref.load(), DIMS, weighted=True).ptemp,
    )


def test_common_mask():
    prod, ref = _grid(0), _grid(1)
    prod["ptemp"][0, 0, 0, 0] = np.nan
    ref["ptemp"][1, 1, 1, 1] = np.nan
    ref["other"] = ref.ptemp.isel(z=0)
    pm, rm = common_mask(prod, ref)
    for ds in (pm, rm):
        assert int(ds.ptemp.isnull().sum()) == 2
    xr.testing.assert_identical(rm.other, ref.other)
    assert int(prod.ptemp.isnull().sum()) == 1  # inputs untouched


def test_common_mask_skips_different_coords():
    prod, ref = _grid(0), _grid(1)
    ref = ref.assign_coords(time=ref.time + pd.Timedelta("1D"))
    ref["ptemp"][0, 0, 0, 0] = np.nan
    pm, _ = common_mask(prod, ref)
    assert int(pm.ptemp.isnull().sum()) == 0


def test_cell_weights_not_vertical():
    w = cell_weights(_grid(), "ptemp", DIMS, vertical=False)
    assert set(w.dims) == {"y", "x"}
    assert cell_weights(_grid(), "ptemp", ["time", "z"], vertical=False) is None


def test_vinterp_marks_regridding():
    from armoor.interp import VINTERP_ATTR, is_vinterp, vinterp

    ds = _grid()
    assert not is_vinterp(ds)
    out = vinterp(ds, "depth", xr.DataArray([5.0, 20.0], dims="z", name="depth"))
    assert out.attrs[VINTERP_ATTR] == "depth"
    assert is_vinterp(out)


class TestStatsCompVerticalWeights:
    """comp: the vertical is weighted unless both datasets were regridded"""

    def _means(self, prod_vinterp, ref_vinterp):
        from armoor.comp.stats import StatsComp

        prod, ref = _grid(0), _grid(1)
        if prod_vinterp:
            prod.attrs["vinterp"] = "depth"
        if ref_vinterp:
            ref.attrs["vinterp"] = "depth"
        dtprod, _, _ = StatsComp(
            {"trange_seq": {}, "vrange": {}}, prod, ref, ["time", "z"], weighted=True
        ).compute()
        return float(dtprod["mean"]["ptemp"].isel(y=0, x=0)), prod

    def test_native_levels_weighted(self):
        got, prod = self._means(False, False)
        w = xr.DataArray([10.0, 25.0, 40.0], dims="z")
        da = prod.ptemp.isel(y=0, x=0)
        assert got == pytest.approx(float((da * w).sum() / (w.sum() * da.sizes["time"])))

    def test_one_side_regridded_on_the_other_weighted(self):
        assert self._means(True, False)[0] == self._means(False, False)[0]

    def test_both_regridded_not_weighted(self):
        got, prod = self._means(True, True)
        assert got == pytest.approx(float(prod.ptemp.isel(y=0, x=0).mean()))


def test_weighted_keeps_attrs_like_unweighted():
    ds = _grid().assign_attrs(data_name="glo12")
    ds["ptemp"].attrs["units"] = "degC"
    for keep in (True, False):
        with xr.set_options(keep_attrs=keep):
            unweighted = mean(ds, ["y", "x"])
            weighted = mean(ds, ["y", "x"], weighted=True)
        assert weighted.attrs == unweighted.attrs
        assert weighted.ptemp.attrs == unweighted.ptemp.attrs
