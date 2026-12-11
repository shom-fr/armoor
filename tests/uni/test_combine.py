"""Unit tests for armoor.combine"""

import numpy as np
import pandas as pd
import pytest
import xarray as xr

from armoor import ArmoorError
from armoor.combine import combine


def _ds(times, values, **attrs):
    return xr.Dataset(
        {"temp": (["time"], values)}, coords={"time": pd.to_datetime(times)}, attrs=attrs
    )


class TestCombine:
    def test_single_dataset_is_returned(self):
        ds = _ds(["2024-01-01"], [1.0])
        assert combine([ds]) is ds

    def test_several_datasets_without_along_raise(self):
        with pytest.raises(ArmoorError, match="not implemented"):
            combine([_ds(["2024-01-01"], [1.0]), _ds(["2024-01-02"], [2.0])])

    def test_several_datasets_kept_unmerged(self):
        dss = [_ds(["2024-01-01"], [1.0]), _ds(["2024-01-02"], [2.0])]
        assert combine(dss, keep_unmerged=True) == dss

    def test_obs_concat_sorted_by_time(self):
        ds1 = xr.Dataset(
            {"vmax_area": ("obs", [1.0, 2.0])},
            coords={"time": ("obs", pd.to_datetime(["2020-01-02", "2020-01-03"]))},
        )
        ds2 = xr.Dataset(
            {"vmax_area": ("obs", [3.0])}, coords={"time": ("obs", pd.to_datetime(["2020-01-01"]))}
        )
        out = combine([ds1, ds2], ("obs",))
        assert out.sizes["obs"] == 3
        np.testing.assert_array_equal(out.vmax_area, [3.0, 1.0, 2.0])

    def test_unknown_axis_raises(self):
        with pytest.raises(ArmoorError):
            combine([_ds(["2024-01-01"], [1.0])], ("member",))


class TestTrange:
    def test_kept_within_one_range(self):
        trange = "[2024-01-01T00:00:00_2024-01-11T00:00:00["
        dss = [_ds(["2024-01-02"], [1.0], trange=trange), _ds(["2024-01-05"], [2.0], trange=trange)]
        assert combine(dss, ("time",)).attrs["trange"] == trange

    def test_spans_several_ranges(self):
        dss = [
            _ds(["2024-01-02"], [1.0], trange="[2024-01-01T00:00:00_2024-01-11T00:00:00["),
            _ds(["2024-01-15"], [2.0], trange="[2024-01-11T00:00:00_2024-01-21T00:00:00["),
        ]
        out = combine(dss, ("time",))
        assert out.attrs["trange"] == "[2024-01-02T00:00:00_2024-01-15T00:00:00["


class TestTimeZ:
    def _level(self, time, vlevel, value):
        return xr.Dataset(
            {"temp": (["time", "z"], [[value]])},
            coords={"time": pd.to_datetime([time]), "z": [vlevel]},
            attrs={"vlevel": vlevel},
        )

    def test_vlevels_reassembled_per_time_step(self):
        dss = [
            self._level("2024-01-02", 10.0, 2.0),
            self._level("2024-01-01", 10.0, 1.0),
            self._level("2024-01-01", 0.0, 0.0),
            self._level("2024-01-02", 0.0, 3.0),
        ]
        out = combine(dss, ("time", "z"))
        assert dict(out.sizes) == {"time": 2, "z": 2}
        np.testing.assert_array_equal(out.temp, [[0.0, 1.0], [3.0, 2.0]])
        assert "vlevel" not in out.attrs

    def test_vrange_bins_combined_first(self):
        depth = ("z", [0.0, 10.0])
        bin0 = xr.Dataset(
            {"temp": (["time", "z"], [[1.0, np.nan]])},
            coords={"time": pd.to_datetime(["2024-01-01"]), "depth": depth},
            attrs={"vrange": "0-5"},
        )
        bin1 = xr.Dataset(
            {"temp": (["time", "z"], [[np.nan, 2.0]])},
            coords={"time": pd.to_datetime(["2024-01-01"]), "depth": depth},
            attrs={"vrange": "5-20"},
        )
        out = combine([bin0, bin1], ("time", "z"))
        np.testing.assert_array_equal(out.temp, [[1.0, 2.0]])
