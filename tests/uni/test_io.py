"""Unit tests for armoor.io."""

import numpy as np
import pytest
import xarray as xr
import zarr

from armoor.io import (
    write_dataset_to_netcdf,
    write_dataset_to_zarr,
    write_datatree_to_zarr,
    extract_suffix_from_filename,
    is_period_file,
    output_suffix,
    sort_ncs_by_suffix,
)
from armoor.data.load import StagedDataset


class TestOutputSuffix:

    def test_no_attrs_gives_empty_suffix(self):
        assert output_suffix({}) == ""

    def test_time_alone(self):
        assert output_suffix({"time": "2020-01-01"}) == "_2020-01-01"

    def test_trange_alone(self):
        assert output_suffix({"trange": "2020-01-01_to_2020-01-02"}) == "_2020-01-01_to_2020-01-02"

    def test_time_takes_priority_over_trange(self):
        attrs = {"time": "2020-01-01", "trange": "2020-01-01_to_2020-01-02"}
        assert output_suffix(attrs) == "_2020-01-01"

    def test_vlevel_takes_priority_over_vrange(self):
        attrs = {"vlevel": "10.0", "vrange": "0-50"}
        assert output_suffix(attrs) == "_10.0"

    def test_time_and_vlevel_combine(self):
        attrs = {"time": "2020-01-01", "vlevel": "10.0"}
        assert output_suffix(attrs) == "_2020-01-01_10.0"

    def test_trange_and_vrange_combine(self):
        attrs = {"trange": "2020-01-01_to_2020-01-02", "vrange": "0-50"}
        assert output_suffix(attrs) == "_2020-01-01_to_2020-01-02_0-50"


class TestExtractSuffixFromFilename:
    """Regression test for the group-index bug that made `z` a copy of
    `time` whenever both were present in the filename: the code read
    `match_full.group(3)` (the *dates* named group, i.e. the same text as
    `time`) instead of `group(4)` (the actual `pattern_z` capture). This
    silently collapsed distinct vrange/vlevel bins sharing the same
    time/trange into a single sort key in `sort_ncs_by_suffix`, which is
    what caused several vrange-bin datasets to reach
    `_concatenate_datasets` together and raise "Multi-dataset
    concatenation not implemented" for output types like "maps".
    """

    def test_z_is_not_a_copy_of_time_when_both_present(self):
        filename = "prod_2026-07-05T00:00:00_2026-07-06T00:00:00_10-1000.zarr"

        result = extract_suffix_from_filename(filename)

        assert result["time"] == "_2026-07-05T00:00:00_2026-07-06T00:00:00"
        assert result["z"] == "10-1000"

    def test_distinct_vrange_bins_yield_distinct_suffixes(self):
        labels = ("10-1000", "10-100", "100-500", "500-1000")
        results = [
            extract_suffix_from_filename(
                f"prod_2026-07-05T00:00:00_2026-07-06T00:00:00_{label}.zarr"
            )
            for label in labels
        ]

        zs = [r["z"] for r in results]
        assert zs == list(labels)
        assert len(set(zs)) == len(labels)


class TestSortNcsBySuffix:
    """sort_ncs_by_suffix should prefer a StagedDataset's own time/vlevel-like
    attrs over regex-parsing the filename, when they're present."""

    def test_staged_dataset_with_time_and_vlevel_sorted_without_filename_parsing(self):
        nc = StagedDataset("some/opaque/path.zarr", time="2020-01-01T00:00:00", vlevel="10.0")

        result = sort_ncs_by_suffix([nc])

        assert "2020-01-01T00:00:00_10.0" in result
        assert result["2020-01-01T00:00:00_10.0"] == [nc]

    def test_staged_dataset_trange_is_bracket_stripped(self):
        nc = StagedDataset("some/opaque/path.zarr", trange="[2020-01-01T00:00:00_2020-01-31T00:00:00[")

        result = sort_ncs_by_suffix([nc], sort_dim=["time"])

        assert "2020-01-01T00:00:00_2020-01-31T00:00:00" in result

    def test_staged_dataset_without_range_attrs_falls_back_to_filename(self):
        """No time/trange/vlevel/vrange set -> same result as a plain string
        (i.e. the filename gets regex-parsed, same as before this change)."""
        filename = "ref_2020-01-01T00:00:00_10.0.zarr"
        expected = sort_ncs_by_suffix([filename])

        nc = StagedDataset(filename)
        result = sort_ncs_by_suffix([nc])

        assert list(result.keys()) == list(expected.keys())

    def test_plain_string_uses_filename_parsing(self):
        filename = "ref_2020-01-01T00:00:00_10.0.zarr"
        res = extract_suffix_from_filename(filename)

        result = sort_ncs_by_suffix([filename])

        expected_key = f"{res['time']}_{res['z']}" if res.get("time") and res.get("z") else "None"
        assert expected_key in result


class TestPeriodSuffix:
    """Whole-window coloc files (armoor.ranges.tag_period, e.g. comp_alti's mke)."""

    PERIOD = "2024-01-01T00:00:00_2024-12-31T00:00:00"

    def test_period_takes_priority_over_time_and_trange(self):
        attrs = {"period": self.PERIOD, "time": "2020-01-01", "trange": "[a_b["}
        assert output_suffix(attrs) == f"_period_{self.PERIOD}"

    def test_filename_keeps_period_marker(self):
        res = extract_suffix_from_filename(f"ref_period_{self.PERIOD}.zarr")
        assert res["time"] == f"period_{self.PERIOD}"

    def test_period_and_trange_files_sort_apart(self):
        """Same window: the mke file must not land in the ke file's bucket."""
        ke = f"ref_{self.PERIOD}.zarr"
        mke = f"ref_period_{self.PERIOD}.zarr"
        result = sort_ncs_by_suffix([ke, mke], sort_dim=["time"])
        assert result[self.PERIOD] == [ke]
        assert result[f"period_{self.PERIOD}"] == [mke]

    def test_staged_dataset_period_matches_filename_key(self):
        nc = StagedDataset("some/opaque/path.zarr", period=self.PERIOD)
        result = sort_ncs_by_suffix([nc], sort_dim=["time"])
        assert f"period_{self.PERIOD}" in result

    def test_is_period_file(self):
        assert is_period_file(f"ref_period_{self.PERIOD}.zarr")
        assert is_period_file(StagedDataset("x.zarr", period=self.PERIOD))
        assert not is_period_file(f"ref_{self.PERIOD}.zarr")
        assert not is_period_file("ref.zarr")


class TestWriteDatatreeToZarr:
    """Tests for write_datatree_to_zarr."""

    @staticmethod
    def _tree(n):
        ds = xr.Dataset({"ptemp": ("z", np.arange(3, dtype="f4"))}, coords={"z": [0.0, 1.0, 2.0]})
        return xr.DataTree.from_dict({f"prod/data/{i}": ds + i for i in range(n)})

    def test_consolidates_once(self, tmp_path, monkeypatch):
        """Metadata is consolidated once, whatever the number of nodes."""
        calls = []
        consolidate = zarr.consolidate_metadata

        def counted(*args, **kwargs):
            calls.append(args)
            return consolidate(*args, **kwargs)

        monkeypatch.setattr(zarr, "consolidate_metadata", counted)
        path = tmp_path / "all.zarr"
        write_datatree_to_zarr(self._tree(6), path)
        assert len(calls) == 1
        assert xr.open_datatree(path, engine="zarr", consolidated=True).identical(self._tree(6))

    def test_overwrites(self, tmp_path):
        """Nodes of a previous store do not survive."""
        path = tmp_path / "all.zarr"
        write_datatree_to_zarr(self._tree(4), path)
        write_datatree_to_zarr(self._tree(2), path)
        assert set(xr.open_datatree(path, engine="zarr")["prod/data"].children) == {"0", "1"}


class TestFillValue:
    @pytest.mark.parametrize("ext", ["nc", "zarr"])
    def test_int8_flag(self, tmp_path, ext):
        """The int8 flags, too small for the -99999 fill value, are written as is"""
        ds = xr.Dataset(
            {
                "eddy_type": ("obs", np.array([-1, 1], dtype="int8")),
                "center_lat": ("obs", np.array([45.0, np.nan])),
            }
        )
        path = str(tmp_path / f"eddies.{ext}")
        if ext == "nc":
            write_dataset_to_netcdf(ds, path)
            with xr.open_dataset(path) as res:
                res.load()
        else:
            write_dataset_to_zarr(ds, path)
            with xr.open_zarr(path) as res:
                res.load()

        assert res.eddy_type.dtype == "int8"
        np.testing.assert_array_equal(res.eddy_type, [-1, 1])
        np.testing.assert_array_equal(res.center_lat, [45.0, np.nan])
        assert res.center_lat.encoding["_FillValue"] == -99999
