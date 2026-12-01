"""Unit tests for the ref/prod dimension checks of armoor.comp.plot."""

from types import SimpleNamespace

import matplotlib

matplotlib.use("Agg")

import numpy as np  # noqa: E402
import pytest  # noqa: E402
import xarray as xr  # noqa: E402

from armoor import ArmoorError  # noqa: E402
from armoor.comp import plot  # noqa: E402


def test_drop_empty_profiles_keeps_ref_and_prod_paired():
    """A time step or level empty in ref or prod is dropped from both."""
    ref = xr.Dataset({"ptemp": (("time", "z"), np.ones((20, 5)))})
    prod = xr.Dataset({"ptemp": (("z", "time", "member"), np.ones((5, 20, 3)))})
    ref.ptemp[18:, :] = np.nan  # ref empty at the last two times
    prod.ptemp[:, 3, :] = np.nan  # prod empty at time 3
    prod.ptemp[4, :, :] = np.nan  # prod empty at the last level
    prod.ptemp[0, 5, 0] = np.nan  # one missing member value: time kept

    dsprod, dsref = plot._drop_empty_profiles(prod, ref)

    assert dsref.sizes["time"] == dsprod.sizes["time"] == 17
    assert dsref.sizes["z"] == dsprod.sizes["z"] == 4
    assert np.isnan(dsprod.ptemp.sel(member=0).isel(z=0).values).sum() == 1


@pytest.mark.parametrize(
    "ref_sizes, prod_sizes, ok",
    [
        ({"time": 4, "z": 3}, {"z": 3, "time": 4, "member": 2}, True),
        ({"time": 4, "z": 3}, {"time": 5, "z": 3}, False),
        ({"time": 4, "z": 3}, {"time": 4}, False),
        ({"time": 4, "y": 2, "x": 3}, {"time": 4, "y": 2, "x": 2}, False),
    ],
)
def test_check_shared_dims(ref_sizes, prod_sizes, ok):
    ref = xr.DataArray(np.zeros(tuple(ref_sizes.values())), dims=tuple(ref_sizes))
    prod = xr.DataArray(np.zeros(tuple(prod_sizes.values())), dims=tuple(prod_sizes))
    if ok:
        plot._check_shared_dims(ref, prod, "test")
    else:
        with pytest.raises(ArmoorError, match="test: ref and prod must share"):
            plot._check_shared_dims(ref, prod, "test")


def test_diagdisp_pairs_values_by_dims(monkeypatch):
    """Prod stored as (z, time) is scattered against ref (time, z) point by point."""
    values = np.arange(12.0).reshape(4, 3)
    ref = xr.Dataset({"ptemp": (("time", "z"), values)}, attrs={"data_name": "argo"})
    prod = xr.Dataset({"ptemp": (("z", "time"), values.T)}, attrs={"data_name": "model"})
    seen = {}

    def fake_diagdisp(x_data, y_data, ax, **kwargs):
        seen["x"], seen["y"] = x_data.values.ravel(), y_data.values.ravel()

    monkeypatch.setattr(plot, "diagdisp", fake_diagdisp)
    plot.PlotComp.diagdisp(SimpleNamespace(), ref, prod, "ptemp", "{varname}", "f.png")
    np.testing.assert_array_equal(seen["x"], seen["y"])
