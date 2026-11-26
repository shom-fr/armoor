"""
Unit tests for open_decode_* functions.

This test suite uses pytest and numpy-style docstrings to test all the 
open_decode_* functions with sample data files stored in the library's 
test data directory.
"""

import dask.array as da
import pytest
import xarray as xr
import numpy as np
import pandas as pd
from pathlib import Path
import tempfile
import netCDF4 as nc4
from datetime import datetime

from armoor import ROOTDIR, ArmoorError
from armoor.data.open_decode import (
    open_decode,
    open_decode_arpege_insta,
    open_decode_sst_satellite,
    open_decode_alti_satellite,
    _broadcast_depth_lazily,
    _croco_faces_to_rho,
    _hycom_faces_to_t,
    _combine_model_files,
    open_decode_cmems_model,
    open_decode_hycom,
    open_decode_woa18,
    open_decode_bobyclim,
    open_decode_cora_insitu,
    open_decode_cmems_insitu,
    open_decode_odar,
    open_decode_croco,
    _check_units_from_cfspecs,
    open_decode_eddy_pet,
    open_decode_eddy_sacso,
    open_decode_eddy_shoot,
    get_paths,
    register_cf,
    get_decoder,
    ArmoorDecoder,
    ArpegeInstaDecoder,
    BobyclimDecoder,
    CmemsInsituDecoder,
    CmemsModelDecoder,
    CoraInsituDecoder,
    CrocoDecoder,
    EddyPetDecoder,
    EddySacsoDecoder,
    EddyShootDecoder,
    HycomDecoder,
    OdarDecoder,
    SloopDecoder,
    SstSatelliteDecoder,
    SshSatelliteDecoder,
    Woa18Decoder,
)

# Test data directory
TEST_DATA_DIR = Path(ROOTDIR) / "_samples"


@pytest.fixture(scope="module", autouse=True)
def register_and_reset_cf():
    """Register armoor CF specs for the module and reset xoa.meta registry on teardown."""
    import xoa.meta as xmeta
    register_cf()
    yield
    xmeta.reset_cache(memory=True)


@pytest.fixture(scope="module")
def setup_test_data():
    """
    Create test data directory and sample files for testing.
    
    Returns
    -------
    dict
        Dictionary containing paths to test files for each format.
    """    
    test_files = {}
    
    # Create sample NetCDF files for different formats
    test_files['cmems_model'] = TEST_DATA_DIR / "cmems_glo12_*.nc"
    test_files['hycom'] = TEST_DATA_DIR / "hycom_*.nc"
    test_files['woa18'] = TEST_DATA_DIR / "woa18_*.nc"
    test_files['cmems_sst_l4'] = TEST_DATA_DIR / "cmems_sst_l4.nc"
    test_files['cmems_sst_l3'] = TEST_DATA_DIR / "cmems_sst_l3.nc"
    test_files['cmems_alti_duacs'] = TEST_DATA_DIR / "cmems_duacs_l4.nc"
    test_files['cersat_sst_l3'] = TEST_DATA_DIR / "20210623-IFR-L3C_GHRSST-SSTsubskin-ODYSSEA-GLOB_010_adjusted-v2.0-fv1.0.nc"
    test_files['cmems_insitu_argo'] = TEST_DATA_DIR / "*_PR_PF_*.nc"
    test_files['cmems_insitu_glider'] = TEST_DATA_DIR / "*_PR_GL_*.nc"
    test_files['cmems_insitu_mooring'] = TEST_DATA_DIR / "*_TS_MO_*.nc"
    test_files['cmems_insitu_drifter'] = TEST_DATA_DIR / "*_TS_DB_*.nc"
    test_files['odar_seasoar'] = TEST_DATA_DIR / "seasoar.nc"
    test_files['croco'] = TEST_DATA_DIR / "croco_his.nc"
    test_files['croco_v1'] = TEST_DATA_DIR / "croco_v1.3.nc"
    test_files['eddies_pet'] = TEST_DATA_DIR / "eddy-sample_py-eddy-tracker*"
    test_files['eddies_sacso'] = TEST_DATA_DIR / "eddy-sample_sacso.txt"
    test_files['eddies_shoot'] = TEST_DATA_DIR / "eddy-sample_shoot.nc"

    yield test_files
    
    # Cleanup is handled by pytest tmpdir fixture if needed


# ============================================================================
# Test get_paths function
# ============================================================================

class TestGetPaths:
    """Tests for the get_paths function."""
    
    def test_get_paths_simple_glob(self, tmp_path):
        """
        Test get_paths with simple glob pattern.
        
        Parameters
        ----------
        tmp_path : Path
            Pytest fixture for temporary directory.
        """
        # Create test files
        for i in range(3):
            (tmp_path / f"test_{i}.nc").touch()
        
        pattern = str(tmp_path / "test_*.nc")
        result = get_paths(pattern)
        
        assert len(result) == 3
        assert all(Path(p).exists() for p in result)
    
    def test_get_paths_list_expansion(self, tmp_path):
        """
        Test get_paths with list expansion syntax.
        
        Parameters
        ----------
        tmp_path : Path
            Pytest fixture for temporary directory.
        """
        # Create test files
        (tmp_path / "test_a.nc").touch()
        (tmp_path / "test_b.nc").touch()
        
        pattern = str(tmp_path / "test_[a,b].nc")
        result = get_paths(pattern)
        
        assert len(result) == 2
        assert all(Path(p).exists() for p in result)
    
    def test_get_paths_comma_separated(self, tmp_path):
        """
        Test get_paths with comma-separated paths.
        
        Parameters
        ----------
        tmp_path : Path
            Pytest fixture for temporary directory.
        """
        file1 = tmp_path / "test1.nc"
        file2 = tmp_path / "test2.nc"
        file1.touch()
        file2.touch()
        
        pattern = f"{file1},{file2}"
        result = get_paths(pattern)
        
        assert len(result) == 2
    
    def test_get_paths_empty_pattern(self):
        """Test get_paths raises error for empty pattern."""
        with pytest.raises(Exception):  # Should raise ArmoorError
            get_paths("")
    
    def test_get_paths_not_found(self, tmp_path):
        """Test get_paths raises error when no files found."""
        pattern = str(tmp_path / "nonexistent_*.nc")
        with pytest.raises(Exception):  # Should raise ArmoorError
            get_paths(pattern)
            

class TestOpenDecodeSST:
    """Tests for open_decode_cmems_model function."""
    
    def test_open_decode_cmems_sst_l4(self, setup_test_data):
        """
        Test basic functionality of open_decode_cmems_model.
        
        Parameters
        ----------
        setup_test_data : dict
            Fixture containing test file paths.
        """
        filepath = setup_test_data['cmems_sst_l4']
        result = open_decode_sst_satellite([filepath], fmt="cmems_sst_l4")
        
        assert isinstance(result, xr.Dataset)
        assert 'x' in result.dims
        assert 'y' in result.dims
        assert 'time' in result.dims
        
    def test_open_decode_cmems_sst_l3(self, setup_test_data):
        """
        Test basic functionality of open_decode_cmems_model.
        
        Parameters
        ----------
        setup_test_data : dict
            Fixture containing test file paths.
        """
        filepath = setup_test_data['cmems_sst_l3']
        result = open_decode_sst_satellite([filepath], fmt="cmems_sst_l3")
        
        assert isinstance(result, xr.Dataset)
        assert 'x' in result.dims
        assert 'y' in result.dims
        assert 'time' in result.dims
        
    def test_open_decode_cersat_sst_l3(self, setup_test_data):
        """
        Test basic functionality of open_decode_cmems_model.
        
        Parameters
        ----------
        setup_test_data : dict
            Fixture containing test file paths.
        """
        filepath = setup_test_data['cersat_sst_l3']
        result = open_decode_sst_satellite([filepath], fmt="cersat_sst_l3")
        
        assert isinstance(result, xr.Dataset)
        assert 'x' in result.dims
        assert 'y' in result.dims
        assert 'time' in result.dims

class TestOpenDecodeSSH:
    """Tests for open_decode_alti_satellite function."""
    
    def test_open_decode_cmems_alti_duacs(self, setup_test_data):
        """
        Test basic functionality of open_decode_alti_satellite.
        
        Parameters
        ----------
        setup_test_data : dict
            Fixture containing test file paths.
        """
        filepath = setup_test_data['cmems_alti_duacs']
        result = open_decode_alti_satellite([filepath], fmt="cmems_alti_duacs")

        assert isinstance(result, xr.Dataset)
        assert 'x' in result.dims
        assert 'y' in result.dims
        assert 'time' in result.dims
        # DUACS geostrophic currents are ignored (recomputed from adt like for
        # the models) and must never pose as a total u/v either.
        for var in ('sla', 'slaref', 'ugos', 'vgos', 'ugosa', 'vgosa', 'u', 'v'):
            assert var not in result
        assert 'ssh' in result

# ============================================================================
# Test open_decode_cmems_model
# ============================================================================

class TestOpenDecodeCmemsModel:
    """Tests for open_decode_cmems_model function."""
    
    def test_open_decode_cmems_model_basic(self, setup_test_data):
        """
        Test basic functionality of open_decode_cmems_model.
        
        Parameters
        ----------
        setup_test_data : dict
            Fixture containing test file paths.
        """
        filepath = setup_test_data['cmems_model']
        result = open_decode_cmems_model(get_paths(str(filepath)))
        
        assert isinstance(result, xr.Dataset)
        assert 'x' in result.dims
        assert 'y' in result.dims
        assert 'z' in result.dims
        assert 'time' in result.dims
    
    def test_open_decode_cmems_model_coordinates(self, setup_test_data):
        """
        Test coordinate swapping in open_decode_cmems_model.
        
        Parameters
        ----------
        setup_test_data : dict
            Fixture containing test file paths.
        """
        filepath = setup_test_data['cmems_model']
        result = open_decode_cmems_model(get_paths(str(filepath)))
        
        assert 'lon' in result.coords
        assert 'lat' in result.coords
        assert 'time' in result.coords
        assert len(result.lon.dims) == 2
        assert len(result.lat.dims) == 2
        assert set(('y', 'x')).issubset(result.lon.dims)
        assert set(('y', 'x')).issubset(result.lat.dims)
    
    def test_open_decode_cmems_model_depth_broadcast(self, setup_test_data):
        """
        Test depth broadcasting in open_decode_cmems_model.
        
        Parameters
        ----------
        setup_test_data : dict
            Fixture containing test file paths.
        """
        filepath = setup_test_data['cmems_model']
        result = open_decode_cmems_model(get_paths(str(filepath)))
        
        if 'depth' in result:
            # Depth should be reset to coords
            assert 'depth' in result.coords
            assert len(result.depth.dims) == 4

    def test_combine_does_not_read_the_data(self):
        """Files split by variable and by time are combined lazily."""
        def forbidden(*args, **kwargs):
            raise AssertionError("data has been computed")

        def make(name, start):
            data = da.map_blocks(forbidden, chunks=((1, 1), (3,), (4,), (5,)), dtype="f4",
                                 meta=np.empty((0,) * 4, "f4"))
            lat, lon = np.meshgrid(np.arange(4.0), np.arange(5.0), indexing="ij")
            return xr.Dataset(
                {name: (("time", "z", "y", "x"), data)},
                coords={
                    "time": np.datetime64(start, "ns") + np.arange(2) * np.timedelta64(1, "D"),
                    "depth": ("z", np.array([0.0, 10.0, 50.0])),
                    "lon": (("y", "x"), lon),
                    "lat": (("y", "x"), lat),
                },
            )

        # unsorted, "sal" missing over the second period
        ds = _combine_model_files(
            [make("ptemp", "2024-01-03"), make("ptemp", "2024-01-01"), make("sal", "2024-01-01")]
        )
        ds = _broadcast_depth_lazily(ds)
        assert dict(ds.sizes) == {"time": 4, "z": 3, "y": 4, "x": 5}
        assert ds.get_index("time").is_monotonic_increasing
        assert ds["depth"].dims == ds["ptemp"].dims
        assert isinstance(ds["depth"].data, da.Array)
        np.testing.assert_array_equal(ds["depth"][2, :, 1, 1], [0, 10, 50])
        assert ds["sal"].sizes["time"] == 4

    def test_combine_values_and_duplicates(self):
        """Values follow their date, the first one wins when duplicated."""
        def make(days, offset):
            return xr.Dataset(
                {"ssh": (("time", "x"), da.from_array(np.add.outer(np.array(days) + offset, [0.0, 0.5])))},
                coords={"time": np.datetime64("2024-01-01", "ns") + np.array(days) * np.timedelta64(1, "D")},
            )

        ds = _combine_model_files([make([1, 2], 100), make([0, 1], 0)])
        np.testing.assert_array_equal(ds["ssh"][:, 0], [0, 1, 102])

    def test_combine_rejects_different_grids(self):
        """Files on different grids must not be silently merged."""
        def make(shift):
            return xr.Dataset(coords={"lon": (("y", "x"), np.ones((2, 2)) * shift)})

        with pytest.raises(ArmoorError, match="same grid"):
            _combine_model_files([make(0.0), make(1.0)])



# ============================================================================
# Test open_decode_hycom
# ============================================================================

class TestOpenDecodeHycom:
    """Tests for open_decode_hycom function."""
    
    def test_open_decode_hycom_basic(self, setup_test_data):
        """
        Test basic functionality of open_decode_hycom.
        
        Parameters
        ----------
        setup_test_data : dict
            Fixture containing test file paths.
        """
        filepath = setup_test_data['hycom']
        result = open_decode_hycom(get_paths(str(filepath)))
        
        assert isinstance(result, xr.Dataset)
        assert 'x' in result.dims
        assert 'y' in result.dims
        assert 'z' in result.dims
        assert 'time' in result.dims
    
    def test_open_decode_hycom_velocity_shift(self, setup_test_data):
        """
        Test velocity field shifting in open_decode_hycom.
        
        Parameters
        ----------
        setup_test_data : dict
            Fixture containing test file paths.
        """
        filepath = setup_test_data['hycom']
        result = open_decode_hycom(get_paths(str(filepath)))
        
        assert result['u'].dims == result['ptemp'].dims
        assert 'z' in result['u'].dims
    
    def test_open_decode_hycom_reads_whole_time_steps(self, setup_test_data):
        """Each chunk holds one whole time step: one large netCDF read per task."""
        result = open_decode_hycom(get_paths(str(setup_test_data['hycom'])))
        for name in ('ptemp', 'u'):
            da = result[name]
            for dim, dim_chunks in zip(da.dims, da.chunks):
                expected = 1 if dim == 'time' else da.sizes[dim]
                assert set(dim_chunks) == {expected}, (name, dim, dim_chunks)

    def test_open_decode_hycom_velocity_shift_ignores_chunks(self, setup_test_data, monkeypatch):
        """Regression: u/v used to be shifted block by block, wrong along the
        borders of the chunks (e.g. column 1023 of a 1080 wide grid)."""
        import armoor.data.open_decode as od

        paths = get_paths(str(setup_test_data['hycom']))
        whole = open_decode_hycom(paths)
        monkeypatch.setattr(od, "read_chunks", lambda path: {"time": 1, "X": 3, "Y": 2})
        split = open_decode_hycom(paths)
        for name in ('u', 'v'):
            np.testing.assert_allclose(split[name].values, whole[name].values, equal_nan=True)

    @pytest.mark.parametrize("dim, direction", [("x", "right"), ("y", "top")])
    def test_hycom_faces_to_t_matches_xoa_shift_lazily(self, dim, direction):
        """Same result as xoa.grid.shift (data and coordinates), without loading."""
        from xoa.grid import shift

        rng = np.random.default_rng(0)
        data = rng.random((2, 3, 7, 9)).astype("float32")
        data[..., 2, 3] = np.nan
        lat = np.cumsum(rng.random((7, 9)), axis=0).astype("float32")
        u = xr.DataArray(
            data, dims=("time", "z", "y", "x"), coords={"lat": (("y", "x"), lat)}, name="u"
        )
        expected = shift(u, {dim: direction})
        result = _hycom_faces_to_t(u.chunk({"time": 1, "y": 3, "x": 4}), dim, "u")

        assert result.chunks is not None
        assert result.lat.chunks is not None
        assert result.dtype == np.float32
        np.testing.assert_allclose(result.values, expected.values, rtol=1e-6, equal_nan=True)
        np.testing.assert_allclose(result.lat.values, expected.lat.values, rtol=1e-6)

    def test_open_decode_hycom_duplicate_times(self, setup_test_data):
        """
        Test removal of duplicate times in open_decode_hycom.
        
        Parameters
        ----------
        setup_test_data : dict
            Fixture containing test file paths.
        """
        filepath = setup_test_data['hycom']
        result = open_decode_hycom(get_paths(str(filepath)))
        
        # Check no duplicate times
        assert len(result.time) == len(np.unique(result.time))

    def test_open_decode_hycom_sorts_time_across_groups(self, tmp_path):
        """Regression test: per-variable files are grouped by their exact
        time range (_time_key) and concatenated group-by-group in
        `_groups` insertion order, which follows `sorted_paths` (alphabetical
        filename order) -- not chronological order. Naming the
        chronologically later group's files so they sort first (a real
        pattern seen on an actual HYCOM run) used to produce a
        non-monotonic "time" axis, since the post-merge dedup
        (`ds.sel(time=~...duplicated())`) preserves this pre-existing
        order instead of sorting it."""
        src_dir = TEST_DATA_DIR
        n_first = 30
        for var in ("h", "saln", "temp", "u", "v"):
            ds = xr.open_dataset(src_dir / f"hycom_{var}_3D.nc", decode_times=False)
            # Alphabetically-first prefix ("aaa_") gets the chronologically
            # LATER half of the time series; alphabetically-last ("zzz_")
            # gets the EARLIER half -- inverted on purpose.
            ds.isel(time=slice(n_first, None)).to_netcdf(tmp_path / f"aaa_hycom_{var}_3D.nc")
            ds.isel(time=slice(0, n_first)).to_netcdf(tmp_path / f"zzz_hycom_{var}_3D.nc")
            ds.close()

        result = open_decode_hycom(get_paths(str(tmp_path / "*_hycom_*_3D.nc")))

        time_index = pd.DatetimeIndex(result["time"].values)
        assert time_index.is_monotonic_increasing

    def test_open_decode_hycom_model_coordinates(self, setup_test_data):
        """
        Test coordinate swapping in open_decode_hycom.
        
        Parameters
        ----------
        setup_test_data : dict
            Fixture containing test file paths.
        """
        filepath = setup_test_data['hycom']
        result = open_decode_hycom(get_paths(str(filepath)))
        
        assert 'lon' in result.coords
        assert 'lat' in result.coords
        assert 'time' in result.coords
        assert len(result.lon.dims) == 2
        assert len(result.lat.dims) == 2
        assert set(('y', 'x')).issubset(result.lon.dims)
        assert set(('y', 'x')).issubset(result.lat.dims)
        
    def test_open_decode_hycom_model_depth(self, setup_test_data):
        """
        Test depth broadcasting in open_decode_hycom.
        
        Parameters
        ----------
        setup_test_data : dict
            Fixture containing test file paths.
        """
        filepath = setup_test_data['hycom']
        result = open_decode_hycom(get_paths(str(filepath)))
        
        if 'depth' in result:
            # Depth should be reset to coords
            assert 'depth' in result.coords
            assert len(result.depth.dims) == 4
            assert set(('time', 'z', 'y', 'x')).issubset(result.depth.dims)

# ============================================================================
# Test open_decode_woa18
# ============================================================================

class TestOpenDecodeWoa18:
    """Tests for open_decode_woa18 function."""
    
    def test_open_decode_woa18_basic(self, setup_test_data):
        """
        Test basic functionality of open_decode_woa18.
        
        Parameters
        ----------
        setup_test_data : dict
            Fixture containing test file paths.
        """
        filepath = setup_test_data['woa18']
        result = open_decode_woa18(get_paths(str(filepath)))
        
        assert 'x' in result.dims
        assert 'y' in result.dims
        assert 'z' in result.dims
        assert 'time' in result.dims
    
    def test_open_decode_woa18_variable_renaming(self, setup_test_data):
        """
        Test variable renaming in open_decode_woa18.
        
        Parameters
        ----------
        setup_test_data : dict
            Fixture containing test file paths.
        """
        filepath = setup_test_data['woa18']
        result = open_decode_woa18(get_paths(str(filepath)))
        assert 'sal' in result 
        assert 'temp' in result
    
    def test_open_decode_woa18_coordinates(self, setup_test_data):
        """
        Test coordinate swapping in open_decode_hycom.
        
        Parameters
        ----------
        setup_test_data : dict
            Fixture containing test file paths.
        """
        filepath = setup_test_data['woa18']
        result = open_decode_woa18(get_paths(str(filepath)))

        assert 'lon' in result.coords
        assert 'lat' in result.coords
        assert 'time' in result.coords
        assert len(result.lon.dims) == 2
        assert len(result.lat.dims) == 2
        assert set(('y', 'x')).issubset(result.lon.dims)
        assert set(('y', 'x')).issubset(result.lat.dims)
    
    def test_open_decode_woa18_lon_conversion(self, setup_test_data):
        """
        Test longitude conversion in open_decode_woa18.
        
        Parameters
        ----------
        setup_test_data : dict
            Fixture containing test file paths.
        """
        filepath = setup_test_data['woa18']
        result = open_decode_woa18(get_paths(str(filepath)))
        
        # Check that longitudes are in [-180, 180] range
        if 'lon' in result.coords:
            assert result.lon.min() >= -180
            assert result.lon.max() <= 180

    def test_open_decode_woa18_time_survives_netcdf_roundtrip(self, setup_test_data, tmp_path):
        """Regression test: the raw "months since 1955-01-01" units/calendar
        attrs used to survive the ceil/trunc arithmetic that turns "time"
        into a plain 1-12 month index, so saving this dataset to netcdf
        and reopening it (as armoor.data.output does for every
        intermediate file) crashed with "'months since' units only
        allowed for '360_day' calendar" -- the stale attrs must be
        cleared so a plain numeric roundtrip works."""
        filepath = setup_test_data['woa18']
        result = open_decode_woa18(get_paths(str(filepath)))

        assert result["time"].attrs == {}

        nc_path = tmp_path / "woa18_roundtrip.nc"
        result.to_netcdf(nc_path)
        reopened = xr.open_dataset(nc_path)
        assert reopened["time"].values.tolist() == result["time"].values.tolist()

    def test_open_decode_woa18_derives_materialized_ptemp(self, setup_test_data):
        """ptemp must be derived (not left as "temp") and materialized
        (not dask-backed) -- deriving it lazily previously corrupted the
        dask graph once this dataset was later wrapped in further
        dask.delayed/compute calls downstream."""
        filepath = setup_test_data['woa18']
        result = open_decode_woa18(get_paths(str(filepath)))

        assert "ptemp" in result
        assert not result["ptemp"].chunks
        assert "pres" not in result


# ============================================================================
# Test open_decode_cmems_insitu
# ============================================================================

class TestOpenDecodeCmemsInsitu:
    """Tests for open_decode_cmems_insitu function."""
    
    def test_open_decode_cmems_insitu_argo(self, setup_test_data):
        """
        Test open_decode_cmems_insitu with Argo platform.
        
        Parameters
        ----------
        setup_test_data : dict
            Fixture containing test file paths.
        """
        filepath = setup_test_data['cmems_insitu_argo']
        result = open_decode_cmems_insitu(get_paths(str(filepath)), platform='argo')
        
        assert isinstance(result, xr.Dataset)
        assert 'time' in result.dims
        assert 'z' in result.dims
        assert ('time', ) == result.lon.dims
        assert ('time', ) == result.lat.dims
        assert 'depth' in result.coords
        assert set(('time', 'z')).issubset(result.depth.dims)
        
    def test_open_decode_cmems_insitu_glider(self, setup_test_data):
        """
        Test open_decode_cmems_insitu with glider platform.
        
        Parameters
        ----------
        setup_test_data : dict
            Fixture containing test file paths.
        """
        filepath = setup_test_data['cmems_insitu_glider']
        result = open_decode_cmems_insitu(get_paths(str(filepath)), platform='glider')
        
        assert isinstance(result, list)
        assert all(isinstance(ds, xr.Dataset) for ds in result)
        assert all('lon' in ds.coords for ds in result)
        assert all('lat' in ds.coords for ds in result)
        assert all(('time', ) == ds.lon.dims for ds in result)
        assert all(('time', ) == ds.lat.dims for ds in result)
        assert all('depth' in ds.coords for ds in result)
        assert all(set(('time', 'z')).issubset(ds.depth.dims) for ds in result)
        
    def test_open_decode_cmems_insitu_mooring(self, setup_test_data):
        """
        Test open_decode_cmems_insitu with glider platform.
        
        Parameters
        ----------
        setup_test_data : dict
            Fixture containing test file paths.
        """
        filepath = setup_test_data['cmems_insitu_mooring']
        result = open_decode_cmems_insitu(get_paths(str(filepath)), platform='mooring')
        assert isinstance(result, list)
        assert all(isinstance(ds, xr.Dataset) for ds in result)
        assert all('lon' in ds.coords for ds in result)
        assert all('lat' in ds.coords for ds in result)
        assert all(np.float32 == ds.lon.dtype for ds in result)
        assert all(np.float32 == ds.lat.dtype for ds in result)
        assert all('depth' in ds.coords for ds in result)
        # Real moorings vary: some report a fixed position (scalar lon/lat),
        # others a slightly drifting one ((time,) lon/lat) -- both are valid.
        assert all(ds.lon.dims in ((), ('time',)) for ds in result)
        assert all(ds.lat.dims in ((), ('time',)) for ds in result)
        assert all(('z', ) == ds.depth.dims for ds in result)
        
    def test_open_decode_cmems_insitu_drifter(self, setup_test_data):
        """
        Test open_decode_cmems_insitu with glider platform.
        
        Parameters
        ----------
        setup_test_data : dict
            Fixture containing test file paths.
        """
        filepath = setup_test_data['cmems_insitu_drifter']
        result = open_decode_cmems_insitu(get_paths(str(filepath)), platform='drifter')
        assert isinstance(result, list)
        assert all(isinstance(ds, xr.Dataset) for ds in result)
        assert all('lon' in ds.coords for ds in result)
        assert all('lat' in ds.coords for ds in result)
        assert all(np.float32 == ds.lon.dtype for ds in result)
        assert all(np.float32 == ds.lat.dtype for ds in result)
        assert all('depth' in ds.coords for ds in result)
        assert all(('time',) == ds.lon.dims for ds in result)
        assert all(('time',) == ds.lat.dims for ds in result)
        assert all(('z', ) == ds.depth.dims for ds in result)


# ============================================================================
# Test open_decode_odar
# ============================================================================

class TestOpenDecodeOdar:
    """Tests for open_decode_odar function, against the real seasoar.nc
    sample (an ODAR-processed towed-CTD section, no CMEMS/CORA involved)."""

    def test_open_decode_odar_seasoar(self, setup_test_data):
        """
        Test open_decode_odar against a real seasoar section.

        Parameters
        ----------
        setup_test_data : dict
            Fixture containing test file paths.
        """
        filepath = setup_test_data['odar_seasoar']
        result = open_decode_odar(get_paths(str(filepath)))

        assert isinstance(result, list)
        assert len(result) == 1
        ds = result[0]
        assert isinstance(ds, xr.Dataset)
        assert 'time' in ds.dims
        assert 'z' in ds.dims
        assert 'depth' not in ds.dims  # renamed to "z", kept as a coordinate
        assert ('time',) == ds.lon.dims
        assert ('time',) == ds.lat.dims
        assert 'depth' in ds.coords
        assert ('z',) == ds.depth.dims
        # Raw sensor output, not yet derived -- oceanvars.sel_sal() does that
        # lazily downstream (see TestOceanVars in test_oceanvars.py).
        assert 'conduct' in ds.data_vars
        assert 'sal' not in ds.data_vars
        assert np.issubdtype(ds.time.dtype, np.datetime64)
        assert ds.attrs.get('ODAR_DATASET_TYPE') == 'seasoar'


# ============================================================================
# Test open_decode_croco
# ============================================================================

class TestOpenDecodeCroco:
    """Tests for open_decode_croco function."""
    
    def test_open_decode_croco_basic(self, setup_test_data):
        """
        Test basic functionality of open_decode_croco.
        
        Parameters
        ----------
        setup_test_data : dict
            Fixture containing test file paths.
        """
        filepath = setup_test_data['croco']
        result = open_decode_croco([filepath])
        
        assert isinstance(result, xr.Dataset)
        assert set(('time', 'z', 'y', 'x')).issubset(result.dims)
        assert 'lon' in result.coords
        assert 'lat' in result.coords
        assert 'time' in result.coords
        assert len(result.lon.dims) == 2
        assert len(result.lat.dims) == 2
        assert set(('y', 'x')).issubset(result.lon.dims)
        assert set(('y', 'x')).issubset(result.lat.dims)
        
    def test_open_decode_croco_reads_whole_time_steps(self, setup_test_data):
        """Each chunk holds one whole time step: one large netCDF read per task."""
        result = open_decode_croco([setup_test_data['croco']])
        for name in ('ptemp', 'sal', 'depth'):
            da = result[name]
            for dim, dim_chunks in zip(da.dims, da.chunks):
                expected = 1 if dim == 'time' else da.sizes[dim]
                assert set(dim_chunks) == {expected}, (name, dim, dim_chunks)

    def test_open_decode_croco_v1(self, setup_test_data):
        """
        Test basic functionality of open_decode_croco.
        
        Parameters
        ----------
        setup_test_data : dict
            Fixture containing test file paths.
        """
        filepath = setup_test_data['croco_v1']
        result = open_decode_croco([filepath])
        
        assert isinstance(result, xr.Dataset)
        assert set(('time', 'z', 'y', 'x')).issubset(result.dims)
        assert 'lon' in result.coords
        assert 'lat' in result.coords
        assert 'time' in result.coords
        assert len(result.lon.dims) == 2
        assert len(result.lat.dims) == 2
        assert set(('y', 'x')).issubset(result.lon.dims)
        assert set(('y', 'x')).issubset(result.lat.dims)
        
    
    def test_open_decode_croco_sigma_decode(self, setup_test_data):
        """
        Test sigma coordinate decoding in open_decode_croco.
        
        Parameters
        ----------
        setup_test_data : dict
            Fixture containing test file paths.
        """
        filepath = setup_test_data['croco']
        result = open_decode_croco([filepath])
        
        # Sigma coordinates should be removed after decoding
        assert 'sig_rho' not in result.dims
        assert 'sig_w' not in result.dims
        assert 'z' in result.dims
        assert 'depth' in result.coords
        assert set(('time', 'z', 'y', 'x')).issubset(result.depth.dims)
        # float32 halves the size of the largest variable (see _finalize_croco)
        assert result.depth.dtype == np.float32
    
    def test_open_decode_croco_velocity_stagger(self, setup_test_data):
        """
        Test velocity field destaggering in open_decode_croco.
        
        Parameters
        ----------
        setup_test_data : dict
            Fixture containing test file paths.
        """
        filepath = setup_test_data['croco']
        result = open_decode_croco([filepath])
        
        if 'u' in result and 'v' in result:
            # After relocation, u and v should be on same grid
            assert 'x_u' not in result.dims
            assert 'y_v' not in result.dims
    
    def test_open_decode_croco_rotation(self, setup_test_data):
        """
        Test velocity rotation in open_decode_croco.
        
        Parameters
        ----------
        setup_test_data : dict
            Fixture containing test file paths.
        """
        filepath = setup_test_data['croco']
        result = open_decode_croco([filepath])
        
        # Angle should be removed after rotation
        assert 'angle' not in result

    def test_croco_faces_to_rho_lazy_mean(self):
        """u and v are the lazy means of the cell faces, at the inner rho points."""
        nt, nz, ny, nx = 2, 3, 6, 8  # full rho grid
        rng = np.random.default_rng(0)
        ref = xr.DataArray(
            da.zeros((nt, nz, ny - 2, nx - 2), chunks=1),
            dims=("time", "z", "y_rho", "x_rho"),
            coords={"depth": (("time", "z", "y_rho", "x_rho"), np.ones((nt, nz, ny - 2, nx - 2)))},
            name="ptemp",
        )
        u_np = rng.random((nt, nz, ny, nx - 1)).astype("float32")
        u_np[..., 2, 3] = 0  # land
        v_np = rng.random((nt, nz, ny - 1, nx)).astype("float32")
        # the 4D coordinate at the u points must not be loaded nor kept
        z_u = xr.DataArray(da.ones(u_np.shape, chunks=1), dims=("time", "z", "y_u", "x_u"))
        u = xr.DataArray(
            da.from_array(u_np, chunks=1),
            dims=("time", "z", "y_u", "x_u"),
            coords={"z_u": z_u},
            name="u",
            attrs={"units": "m/s"},
        )
        v = xr.DataArray(da.from_array(v_np, chunks=1), dims=("time", "z", "y_v", "x_v"), name="v")

        out_u = _croco_faces_to_rho(u, "x_u", ref)
        out_v = _croco_faces_to_rho(v, "y_v", ref)

        for out in (out_u, out_v):
            assert out.dims == ref.dims
            assert out.chunks is not None
            assert "z_u" not in out.coords and "depth" in out.coords
            assert out.dtype == np.float32
        assert out_u.name == "u" and out_u.attrs["units"] == "m/s"
        u_masked = np.where(u_np == 0, np.nan, u_np)
        np.testing.assert_allclose(
            out_u.values, 0.5 * (u_masked[..., 1:-1, :-1] + u_masked[..., 1:-1, 1:]), rtol=1e-6
        )
        np.testing.assert_allclose(
            out_v.values, 0.5 * (v_np[..., :-1, 1:-1] + v_np[..., 1:, 1:-1]), rtol=1e-6
        )

    def test_croco_faces_to_rho_bad_shape(self):
        ref = xr.DataArray(np.zeros((2, 4, 6)), dims=("z", "y_rho", "x_rho"))
        u = xr.DataArray(np.ones((2, 9, 7)), dims=("z", "y_u", "x_u"), name="u")
        with pytest.raises(ArmoorError):
            _croco_faces_to_rho(u, "x_u", ref)


# ============================================================================
# Test open_decode_eddies
# ============================================================================

class TestOpenDecodeEddies:
    """Tests for the open_decode_eddy_* functions."""
    
    def test_eddy_dataset_set_attrs(self, setup_test_data):
        """
        Test attribute replacement/assignment for eddies using cf_eddies.cfg 
        file with xoa.meta.get_meta_specs("eddies").

        Parameters
        ----------
        setup_test_data : dict
            Fixture containing test file paths.
        """
        import xoa.meta as xmeta
        
        filepath = setup_test_data['eddies_sacso']
        ds = open_decode_eddy_sacso(get_paths(str(filepath)))
        cfspecs = xmeta.get_meta_specs("eddies")
        ds = cfspecs.decode(ds)
        
        assert isinstance(ds, xr.Dataset)
        assert ds.y_cen.attrs != {}
        assert ds.x_cen.attrs != {}
        assert ds.y_vmax_contour.attrs != {}
        assert ds.x_vmax_contour.attrs != {}
        assert ds.a_ell.attrs != {}
        assert ds.b_ell.attrs != {}
        assert ds.angle_ell.attrs != {}
        
    def test_check_units_from_cfspecs(self):
        """
        Test _check_units_from_cfspecs alignment of vars values/attributes with cfspecs
        """
        # Info on cfspecs : {'vmax_radius':'m', 'vmax_area':'m2', 'a_ell':'km'}      
        ds = xr.Dataset(
            data_vars={
                "vmax_radius": (
                    ["obs", "nb_sample"], 
                    [[1000]],
                    {'units':'m'},                    
                ),
                "vmax_area": (
                    ["obs", "nb_sample"], 
                    [[20]],
                    {'units':'km2'},                    
                ),
                "a_ell": (
                    ["obs", "nb_sample"], 
                    [[5000]],
                    {'units':'m'},                    
                )
            })
        ds = _check_units_from_cfspecs(ds)
        
        # Test if dataset out of function frame is preserved
        assert isinstance(ds, xr.Dataset)
        assert set(["obs", "nb_sample"]).issubset(ds.dims)
        assert "vmax_radius" in ds.data_vars
        assert "vmax_area" in ds.data_vars
        assert "a_ell" in ds.data_vars
        # Test if function works
        assert ds.vmax_radius == pytest.approx(1000)
        assert ds.vmax_radius.attrs['units'] == 'm'
        assert ds.vmax_area == pytest.approx(20e6)
        assert ds.vmax_area.attrs['units'] == 'm2'
        assert ds.a_ell == pytest.approx(5)
        assert ds.a_ell.attrs['units'] == 'km'

    def test_open_decode_eddies_pet(self, setup_test_data):
        """
        Test open_decode with py-eddy-tracker format.

        Parameters
        ----------
        setup_test_data : dict
            Fixture containing test file paths.
        """
        filepath = setup_test_data['eddies_pet']
        ds = open_decode_eddy_pet(get_paths(str(filepath)))

        assert isinstance(ds, xr.Dataset)
        assert set(["obs", "nb_sample"]).issubset(ds.dims)
        assert set(["time",]).issubset(ds.coords)
        assert ds.time.dims == ("obs",)
        assert "eddy_type" in ds.data_vars
        assert "x_vmax_contour" in ds.data_vars
        assert "y_vmax_contour" in ds.data_vars
        assert "x_cen" in ds.data_vars
        assert "y_cen" in ds.data_vars
        assert "vmax_radius" in ds.data_vars

    def test_open_decode_eddies_sacso(self, setup_test_data):
        """
        Test open_decode with sacso format.

        Parameters
        ----------
        setup_test_data : dict
            Fixture containing test file paths.
        """
        filepath = setup_test_data['eddies_sacso']
        ds = open_decode_eddy_sacso(get_paths(str(filepath)))

        assert isinstance(ds, xr.Dataset)
        assert set(["obs", "nb_sample"]).issubset(ds.dims)
        assert set(["time",]).issubset(ds.coords)
        assert ds.time.dims == ("obs",)
        assert "eddy_type" in ds.data_vars
        assert "x_vmax_contour" in ds.data_vars
        assert "y_vmax_contour" in ds.data_vars
        assert "x_cen" in ds.data_vars
        assert "y_cen" in ds.data_vars
        assert "vmax_area" in ds.data_vars

    def test_open_decode_eddies_shoot(self, setup_test_data):
        """
        Test open_decode with shoot format.

        Parameters
        ----------
        setup_test_data : dict
            Fixture containing test file paths.
        """
        filepath = setup_test_data['eddies_shoot']
        ds = open_decode_eddy_shoot(get_paths(str(filepath)))

        assert isinstance(ds, xr.Dataset)
        assert set(["obs", "nb_sample"]).issubset(ds.dims)
        assert set(["time",]).issubset(ds.coords)
        assert ds.time.dims == ("obs",)
        assert "eddy_type" in ds.data_vars
        assert "x_vmax_contour" in ds.data_vars
        assert "y_vmax_contour" in ds.data_vars
        assert "x_cen" in ds.data_vars
        assert "y_cen" in ds.data_vars
        assert "vmax_radius" in ds.data_vars


# ============================================================================
# Test open_decode main dispatcher
# ============================================================================

class TestOpenDecode:
    """Tests for the main open_decode dispatcher function."""
    
    def test_open_decode_cmems_model(self, setup_test_data):
        """
        Test open_decode with cmems_model format.
        
        Parameters
        ----------
        setup_test_data : dict
            Fixture containing test file paths.
        """
        filepath = setup_test_data['cmems_model']
        result = open_decode(str(filepath), fmt='cmems_model')
        
        assert isinstance(result, xr.Dataset)
    
    def test_open_decode_hycom(self, setup_test_data):
        """
        Test open_decode with hycom format.
        
        Parameters
        ----------
        setup_test_data : dict
            Fixture containing test file paths.
        """
        filepath = setup_test_data['hycom']
        result = open_decode(str(filepath), fmt='hycom')
        
        assert isinstance(result, xr.Dataset)
    
    def test_open_decode_odar(self, setup_test_data):
        """
        Test open_decode with odar format.

        Parameters
        ----------
        setup_test_data : dict
            Fixture containing test file paths.
        """
        filepath = setup_test_data['odar_seasoar']
        result = open_decode(str(filepath), fmt='odar')

        assert isinstance(result, list)
        assert len(result) == 1

    def test_open_decode_unknown_format(self, setup_test_data):
        """
        Test open_decode raises error for unknown format.
        
        Parameters
        ----------
        setup_test_data : dict
            Fixture containing test file paths.
        """
        filepath = setup_test_data['croco']
        with pytest.raises(Exception):
            open_decode(str(filepath), fmt='unknown_format')

    def test_get_decoder_raises_armoor_error_for_unknown_fmt(self):
        """get_decoder itself must raise a clear ArmoorError, not the old
        broken `raise logger.error(...)` (which actually raised a TypeError
        with no useful message)."""
        with pytest.raises(ArmoorError, match="unknown_format"):
            get_decoder("unknown_format")

    @pytest.mark.parametrize("fmt,decoder_cls", [
        ("cmems_insitu", CmemsInsituDecoder),
        ("cora_insitu", CoraInsituDecoder),
        ("cmems_model", CmemsModelDecoder),
        ("armoor", ArmoorDecoder),
        ("cmems_sst_l4", SstSatelliteDecoder),
        ("cmems_sst_l3", SstSatelliteDecoder),
        ("cersat_sst_l3", SstSatelliteDecoder),
        ("cmems_alti_duacs", SshSatelliteDecoder),
        ("hycom", HycomDecoder),
        ("hycom3d", HycomDecoder),
        ("croco", CrocoDecoder),
        ("croco_xios", CrocoDecoder),
        ("sloop", SloopDecoder),
        ("arpege_insta", ArpegeInstaDecoder),
        ("woa18", Woa18Decoder),
        ("bobyclim", BobyclimDecoder),
        ("odar", OdarDecoder),
    ])
    def test_get_decoder_registry_completeness(self, fmt, decoder_cls):
        """Every reachable fmt (including hycom/hycom3d and croco/croco_xios
        aliases) must resolve to its expected Decoder class."""
        assert isinstance(get_decoder(fmt), decoder_cls)

    @pytest.mark.parametrize("fmt,platform", [
        ('cmems_insitu', 'argo'),
        ('cmems_insitu', 'glider'),
        ('cmems_insitu', 'mooring'),
        ('cmems_insitu', 'drifter'),
    ])
    def test_open_decode_insitu_platforms(self, setup_test_data, fmt, platform):
        """
        Test open_decode with different in-situ platforms.
        
        Parameters
        ----------
        setup_test_data : dict
            Fixture containing test file paths.
        fmt : str
            Format name.
        platform : str
            Platform type.
        """
        if platform == 'argo':
            filepath = setup_test_data['cmems_insitu_argo']
        elif platform == 'glider':
            filepath = setup_test_data['cmems_insitu_glider']
        elif platform == 'mooring':
            filepath = setup_test_data['cmems_insitu_mooring']
        elif platform == 'drifter':
            filepath = setup_test_data['cmems_insitu_drifter']
        
        result = open_decode(str(filepath), fmt=fmt, platform=platform)
        
        assert result is not None


# ============================================================================
# Test open_decode_bobyclim
# ============================================================================

def _write_bobyclim_nc(path, time_values, time_dtype="datetime"):
    """Write a minimal synthetic Bobyclim-like netCDF file."""
    lon = np.linspace(-10., 0., 5)
    lat = np.linspace(40., 50., 4)
    depth = np.array([10., 50., 100.])
    nz, ny, nx = len(depth), len(lat), len(lon)
    nt = len(time_values)

    with nc4.Dataset(path, "w") as ds:
        ds.createDimension("time", nt)
        ds.createDimension("depth", nz)
        ds.createDimension("lat", ny)
        ds.createDimension("lon", nx)

        t_var = ds.createVariable("time", "f4", ("time",))
        if time_dtype == "datetime":
            t_var.units = "days since 2000-01-01"
            t_var.calendar = "standard"
            t_var[:] = time_values
        else:
            t_var[:] = time_values

        lon_var = ds.createVariable("lon", "f4", ("lon",))
        lon_var[:] = lon
        lat_var = ds.createVariable("lat", "f4", ("lat",))
        lat_var[:] = lat
        d_var = ds.createVariable("depth", "f4", ("depth",))
        d_var[:] = depth

        t_data = ds.createVariable("votemper", "f4", ("time", "depth", "lat", "lon"))
        t_data[:] = np.random.rand(nt, nz, ny, nx) * 20 + 5
        s_data = ds.createVariable("vosaline", "f4", ("time", "depth", "lat", "lon"))
        s_data[:] = np.random.rand(nt, nz, ny, nx) * 5 + 33


class TestOpenDecodeBobyclim:
    """Tests for open_decode_bobyclim.

    NOTE: these tests use synthetic netCDF files — open_decode_bobyclim has
    NOT been validated against real Bobyclim files.
    """

    def test_emits_user_warning(self, tmp_path):
        """open_decode_bobyclim must emit a UserWarning on every call."""
        nc_file = tmp_path / "bobyclim.nc"
        _write_bobyclim_nc(nc_file, time_values=[0., 31., 59.])

        with pytest.warns(UserWarning, match="not been tested"):
            open_decode_bobyclim([str(nc_file)])

    def test_output_is_dataset(self, tmp_path):
        """open_decode_bobyclim must return an xarray.Dataset."""
        nc_file = tmp_path / "bobyclim.nc"
        _write_bobyclim_nc(nc_file, time_values=[0., 31., 59.])

        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)
            result = open_decode_bobyclim([str(nc_file)])

        assert isinstance(result, xr.Dataset)

    def test_variable_renaming(self, tmp_path):
        """votemper/vosaline must be renamed to temp/sal."""
        nc_file = tmp_path / "bobyclim.nc"
        _write_bobyclim_nc(nc_file, time_values=[0., 31., 59.])

        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)
            result = open_decode_bobyclim([str(nc_file)])

        assert "temp" in result
        assert "sal" in result
        assert "votemper" not in result
        assert "vosaline" not in result

    def test_2d_grid_construction(self, tmp_path):
        """1D lon/lat must be promoted to 2D (y, x) grid."""
        nc_file = tmp_path / "bobyclim.nc"
        _write_bobyclim_nc(nc_file, time_values=[0., 31., 59.])

        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)
            result = open_decode_bobyclim([str(nc_file)])

        assert "lon" in result.coords
        assert "lat" in result.coords
        assert result["lon"].ndim == 2
        assert result["lat"].ndim == 2
        assert set(("y", "x")).issubset(result["lon"].dims)

    def test_time_normalised_to_monthly_indices(self, tmp_path):
        """Time axis must be normalised to integer monthly indices 1–12."""
        nc_file = tmp_path / "bobyclim.nc"
        # datetime-encoded: Jan, Apr, Jul → months 1, 4, 7
        time_values = [0., 90., 181.]  # approx days-since-2000 for Jan/Apr/Jul
        _write_bobyclim_nc(nc_file, time_values=time_values)

        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)
            result = open_decode_bobyclim([str(nc_file)])

        t = result["time"].values
        assert t.dtype in (np.int32, np.int64, np.float32, np.float64)
        assert np.all(t >= 1)
        assert np.all(t <= 12)

    def test_dispatcher_routes_to_bobyclim(self, tmp_path):
        """open_decode with fmt='bobyclim' must call open_decode_bobyclim."""
        nc_file = tmp_path / "bobyclim.nc"
        _write_bobyclim_nc(nc_file, time_values=[0., 31., 59.])

        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)
            result = open_decode(str(nc_file), fmt="bobyclim")

        assert isinstance(result, xr.Dataset)


# ============================================================================
# Parametrized tests for robustness
# ============================================================================

@pytest.mark.parametrize("sort_results", [True, False])
def test_get_paths_sorting(tmp_path, sort_results):
    """
    Test get_paths with different sorting options.
    
    Parameters
    ----------
    tmp_path : Path
        Pytest fixture for temporary directory.
    sort_results : bool
        Whether to sort results.
    """
    # Create files in non-alphabetical order
    for name in ['c.nc', 'a.nc', 'b.nc']:
        (tmp_path / name).touch()
    
    pattern = str(tmp_path / "*.nc")
    result = get_paths(pattern, sort_results=sort_results)
    
    assert len(result) == 3
    if sort_results:
        assert result == sorted(result)


class TestDecoderFixedLevels:
    """Decoder.fixed_levels declares whether a format's native "z"
    indices are at fixed depths -- used by armoor-data's native-level
    fallback instead of inspecting the depth field."""

    @pytest.mark.parametrize("fmt", ["croco", "croco_xios", "hycom", "hycom3d"])
    def test_terrain_following_formats(self, fmt):
        from armoor.data.open_decode import get_decoder
        assert get_decoder(fmt).fixed_levels is False

    @pytest.mark.parametrize("fmt", ["cmems_model", "cmems_insitu", "armoor"])
    def test_fixed_level_formats(self, fmt):
        from armoor.data.open_decode import get_decoder
        assert get_decoder(fmt).fixed_levels is True


class TestPreferAdjusted:
    """Argo X_ADJUSTED values win over the raw X, point by point."""

    @staticmethod
    def _raw():
        nan = np.nan
        return xr.Dataset(
            {
                "TEMP": (("TIME", "DEPTH"), np.array([[10.0, 11.0], [12.0, 13.0]], "f4")),
                "TEMP_ADJUSTED": (("TIME", "DEPTH"), np.array([[10.5, nan], [nan, nan]], "f4")),
                "TEMP_QC": (("TIME", "DEPTH"), np.array([[1.0, 1.0], [1.0, 1.0]], "f4")),
                "TEMP_ADJUSTED_QC": (("TIME", "DEPTH"), np.array([[2.0, nan], [nan, nan]], "f4")),
                "PSAL_ADJUSTED": (("TIME", "DEPTH"), np.array([[35.0, 35.1], [35.2, 35.3]], "f4")),
            },
            coords={
                "PRES": (("TIME", "DEPTH"), np.array([[5.0, 50.0], [5.0, 50.0]], "f4"),
                         {"units": "decibar"}),
                "PRES_ADJUSTED": (("TIME", "DEPTH"), np.array([[5.5, 50.5], [nan, nan]], "f4")),
            },
        )

    def test_merges_adjusted_then_raw(self):
        from armoor.data.open_decode import _prefer_adjusted

        out = _prefer_adjusted(self._raw())
        np.testing.assert_array_equal(out["TEMP"], [[10.5, 11.0], [12.0, 13.0]])
        np.testing.assert_array_equal(out["TEMP_QC"], [[2.0, 1.0], [1.0, 1.0]])
        np.testing.assert_array_equal(out["PRES"], [[5.5, 50.5], [5.0, 50.0]])
        assert "PRES" in out.coords and out["PRES"].attrs == {"units": "decibar"}
        assert not [name for name in out.variables if "ADJUSTED" in name]

    def test_adjusted_only_is_renamed(self):
        from armoor.data.open_decode import _prefer_adjusted

        out = _prefer_adjusted(self._raw())
        np.testing.assert_array_equal(out["PSAL"], self._raw()["PSAL_ADJUSTED"])


def test_eddy_type_has_cf_flags():
    """eddy_type is an int8 with CF flag_values/flag_meanings, whatever the tracker"""
    from armoor.data.open_decode import EDDY_TYPE_ATTRS, _eddy_type_var

    dims, data, attrs = _eddy_type_var([-1, 1, 1])
    assert dims == ["obs"]
    assert data.dtype == np.int8
    assert list(attrs["flag_values"]) == [-1, 1]
    assert attrs["flag_meanings"] == "cyclone anticyclone"
    assert attrs is not EDDY_TYPE_ATTRS
