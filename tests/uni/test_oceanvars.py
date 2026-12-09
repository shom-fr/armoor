from unittest.mock import MagicMock, patch

import numpy as np
import pandas as pd
import pytest
import xarray as xr

from armoor import ArmoorError
from armoor.oceanvars import OceanVars


class TestOceanVars:

    def setup_method(self):
        """Setup test data"""
        
        self.time = pd.to_datetime([1, 2, 3], unit="D", origin=pd.Timestamp("2000-01-01"))
        self.lat = np.array([45.0, 46.0])
        self.lon = np.array([2.0, 3.0])
        self.depth = np.array([0, 10, 20])
        self.temp = np.array([[[20.0, 19.0], [18.0, 17.0]],
                             [[19.5, 18.5], [17.5, 16.5]],
                             [[19.0, 18.0], [17.0, 16.0]]])
        self.sal = np.array([[[35.0, 35.1], [35.2, 35.3]],
                            [[35.1, 35.2], [35.3, 35.4]],
                            [[35.2, 35.3], [35.4, 35.5]]])
        self.pres = np.array([[[0.0, 0.0], [0.0, 0.0]],
                             [[10.0, 10.0], [10.0, 10.0]],
                             [[20.0, 20.0], [20.0, 20.0]]])
        self.ssh = np.array([[[0.2, 0.15],
                             [0.05, 0.8]],
                             [[0.4, 0.9],
                             [0.5, 0.2]],
                             [[0.4, 0.5],
                              [0.2, 0.3]]])
        
        self.sla = np.array([[[0.2, 0.15],
                     [0.05, 0.8]],
                     [[0.4, 0.9],
                     [0.5, 0.2]],
                     [[0.4, 0.5],
                      [0.2, 0.3]]])
        
        
        self.u = np.array([[[0.02, 0.1],
                     [0.02, 0.08]],
                     [[0.1, 0.3],
                     [0.2, 0.05]],
                     [[0.1, 0.3],
                      [0.1, 0.2]]])
        
        self.v = np.array([[[-0.02, 0.2],
             [0.05, -0.04]],
             [[-0.1, 0.15],
             [0.2, 0.05]],
             [[-0.1, 0.3],
              [0.1, -0.2]]])
        
        
        self.ds = xr.Dataset({
            'temp': (['depth', 'lat', 'lon'], self.temp),
            'sal': (['depth', 'lat', 'lon'], self.sal),
            'pres': (['depth', 'lat', 'lon'], self.pres),
            'ssh': (['time', 'lat', 'lon'], self.ssh),
            'sla': (['time', 'lat', 'lon'], self.sla),
            'u': (['time', 'lat', 'lon'], self.u),
            'v': (['time', 'lat', 'lon'], self.v),
            'depth': (['depth'], self.depth),
            'time': (['time'], self.time),
            'lat': (['lat'], self.lat),
            'lon': (['lon'], self.lon)
        })

    def test_sel_temp_direct(self):
        """Test direct selection of temperature"""
        result = self.ds.oceanvars.sel_temp()
        assert result is not None
        np.testing.assert_array_equal(result.values, self.temp)

    def test_sel_sal_direct(self):
        """Test direct selection of salinity"""
        result = self.ds.oceanvars.sel_sal()
        assert result is not None
        np.testing.assert_array_equal(result.values, self.sal)

    def test_sel_pres_direct(self):
        """Test direct selection of pressure"""
        result = self.ds.oceanvars.sel_pres()
        assert result is not None
        np.testing.assert_array_equal(result.values, self.pres)

    def test_sel_pres_from_depth(self):
        """Test calculation of pressure from depth"""
        ds_no_pres = self.ds.drop_vars('pres')
        result = ds_no_pres.oceanvars.sel_pres()
        assert result is not None

    @pytest.mark.parametrize("name", ["pres", "ptemp", "pdens", "sndspeed"])
    def test_computed_blocks_are_float32(self, name):
        """The computed blocks are float32, as declared, and not float64 as gsw returns."""
        ds = self.ds.drop_vars(["pres", "ptemp"], errors="ignore").chunk()
        result = ds.oceanvars.sel(name)
        assert result.dtype == np.float32
        assert result.compute().values.dtype == np.float32

    def test_sel_pres_from_depth_precision(self):
        """The float32 pressure stays within 1e-3 dbar of the float64 one."""
        import gsw

        ds = xr.Dataset(
            coords={"depth": ("z", np.array([0.0, 10.0, 1000.0, 6000.0])), "lat": 45.0}
        )
        result = ds.oceanvars.sel_pres()
        expected = gsw.p_from_z(-ds.depth.values, 45.0)
        np.testing.assert_allclose(result.values, expected, atol=1e-3, rtol=0)

    def test_sel_ptemp_computed(self):
        """Test calculation of potential temperature"""
        ds_no_ptemp = self.ds.copy()
        result = ds_no_ptemp.oceanvars.sel_ptemp()
        assert result is not None
        assert result.attrs['standard_name'] == 'sea_water_potential_temperature'
        assert result.attrs['units'] == 'degrees_celsius'

    def test_sel_ptemp_uses_absolute_salinity(self):
        """The practical salinity is converted to absolute salinity before
        computing the potential temperature, from the measured pressure."""
        import gsw
        p = self.pres
        lat = self.lat[None, :, None]
        lon = self.lon[None, None, :]
        sa = gsw.SA_from_SP(self.sal, p, lon, lat)
        expected = gsw.pt_from_CT(sa, gsw.CT_from_t(sa, self.temp, p))
        result = self.ds.oceanvars.sel_ptemp()
        np.testing.assert_allclose(result.values, expected, atol=1e-10)

    def test_sel_ptemp_missing_sal(self):
        """Test potential temperature without salinity"""
        ds_no_sal = self.ds.drop_vars('sal')
        result = ds_no_sal.oceanvars.sel_ptemp()
        assert result is None

    def test_sel_sal_from_conductivity(self):
        """sel_sal() must fall back to gsw.SP_from_C when "sal" is missing
        but raw conductivity is present -- e.g. ODAR-decoded towed-CTD
        sections (seasoar/scanfish/...), which only carry "conduct"."""
        import gsw
        conduct = gsw.C_from_SP(self.sal, self.temp, self.pres)
        ds_conduct = self.ds.drop_vars('sal')
        ds_conduct['conduct'] = (['depth', 'lat', 'lon'], conduct)

        result = ds_conduct.oceanvars.sel_sal()

        assert result is not None
        np.testing.assert_allclose(result.values, self.sal, atol=1e-6)
        assert result.attrs['standard_name'] == 'sea_water_salinity'

    def test_sel_sal_missing_conduct_and_temp(self):
        """No salinity, no conductivity: still None, not an error."""
        ds_no_sal = self.ds.drop_vars('sal')
        result = ds_no_sal.oceanvars.sel_sal()
        assert result is None

    def test_sel_cgeo_zero_for_uniform_section(self):
        """Identical T/S/P at every station (no horizontal density
        gradient) must give ~0 geostrophic velocity everywhere -- the
        simplest possible correctness check for `sel_cgeo`, independent of
        hand-computing an expected dynamic-height value."""
        z = np.array([0.0, 10.0, 20.0])
        n_stations = 4
        temp = np.tile(np.array([18.0, 16.0, 14.0])[:, None], (1, n_stations))
        sal = np.tile(np.array([35.5, 35.6, 35.7])[:, None], (1, n_stations))
        pres = np.tile(z[:, None], (1, n_stations))
        ds = xr.Dataset(
            {
                'temp': (['z', 'time'], temp),
                'sal': (['z', 'time'], sal),
                'pres': (['z', 'time'], pres),
            },
            coords={
                'time': pd.date_range('2024-01-01', periods=n_stations, freq='h'),
                'lon': ('time', np.linspace(-5.0, -4.7, n_stations)),
                'lat': ('time', np.full(n_stations, 48.0)),
            },
        )
        cgeo = ds.oceanvars.sel_cgeo(p_ref=0.0)

        assert cgeo is not None
        assert cgeo.dims == ('pair', 'z')
        assert cgeo.sizes['pair'] == n_stations - 1
        assert cgeo.sizes['z'] == len(z)
        assert 'lon' in cgeo.coords and 'lat' in cgeo.coords
        # Not exactly 0: dynamic-height integration carries its own tiny
        # numerical noise even for a perfectly uniform field. Still ~7
        # orders of magnitude below a real geostrophic signal (0.01-1 m/s).
        np.testing.assert_allclose(cgeo.values, 0.0, atol=1e-6)

    def test_sel_cgeo_fewer_than_two_stations(self):
        """A single-station "section" has no pair to compute a velocity
        between -- must return None, not raise."""
        ds = xr.Dataset(
            {'temp': (['z', 'time'], [[18.0], [16.0]])},
            coords={'time': [pd.Timestamp('2024-01-01')], 'lon': ('time', [-5.0]), 'lat': ('time', [48.0])},
        )
        assert ds.oceanvars.sel_cgeo() is None

    def test_sel_ptemp_from_conductivity(self):
        """sel_ptemp() must derive salinity itself (via sel_sal()'s own
        conductivity fallback) instead of requiring "sal" pre-populated in
        the dataset -- regression test for the ordering bug this exposed:
        sel_ptemp() used to check `"sal" in self.ds` directly, which failed
        whenever comp_vars processes "ptemp" before a lazily-derived "sal"
        gets materialized (see armoor.comp.comparison.Comparison.
        compute_oceanvars, which iterates comp_vars in order)."""
        import gsw
        conduct = gsw.C_from_SP(self.sal, self.temp, self.pres)
        ds_conduct = self.ds.drop_vars('sal')
        ds_conduct['conduct'] = (['depth', 'lat', 'lon'], conduct)

        result = ds_conduct.oceanvars.sel_ptemp()

        assert result is not None
        assert result.attrs['standard_name'] == 'sea_water_potential_temperature'

    def test_sel_pdens_computed(self):
        """Test calculation of potential density"""
        result = self.ds.oceanvars.sel_pdens(ref_dens=0)
        assert result is not None
        assert 'pdens' in self.ds
        assert self.ds['pdens'].attrs['units'] == 'kg m-3'

    def test_computed_attrs(self):
        """The computed variables have their own attributes, not those of an input."""
        ds = self.ds.drop_vars("pres")
        ds["sal"].attrs = {"standard_name": "sea_water_salinity", "long_name": "Salinity"}
        ds["temp"].attrs = {"standard_name": "sea_water_temperature"}
        ds["ptemp"] = ds["temp"].assign_attrs(standard_name="sea_water_potential_temperature")
        ds = ds.drop_vars("temp")
        ds["u"] = ds["sal"] * 0 + 0.3
        ds["v"] = ds["sal"] * 0 + 0.4
        expected = {
            "pdens": "sea_water_sigma_theta",
            "sndspeed": "speed_of_sound_in_sea_water",
            "pres": "sea_water_pressure",
            "temp": "sea_water_temperature",
            "cspeed": "sea_water_speed",
        }
        for name, standard_name in expected.items():
            result = ds.copy().oceanvars.sel(name)
            assert result.attrs["standard_name"] == standard_name, name
            assert result.attrs.get("long_name") != "Salinity", name
        result = ds.copy().oceanvars.sel_pdens(ref_dens=1000)
        assert "standard_name" not in result.attrs
        assert result.attrs["reference_pressure"] == "1000 dbar"
        assert ds.copy().oceanvars.sel("cdir").attrs["units"] == "radian"

    def test_sel_pdens_missing_sal(self):
        """Test potential density without salinity"""
        ds_no_sal = self.ds.drop_vars('sal')
        result = ds_no_sal.oceanvars.sel_pdens()
        assert result is None

    def test_sel_sndspeed(self):
        """Test calculation of sound speed"""
        result = self.ds.oceanvars.sel_sndspeed()
        assert result is not None
        assert 'sndspeed' in self.ds
        assert self.ds['sndspeed'].attrs['units'] == 'm s-1'

    def test_sel_sndspeed_missing_temp(self):
        """Test sound speed without temperature"""
        ds_no_temp = self.ds.drop_vars('temp')
        result = ds_no_temp.oceanvars.sel_sndspeed()
        assert result is None

    def test_sel_mld(self):
        """Test calculation of mld"""
        result = self.ds.oceanvars.sel_mld()
        assert result is not None
        assert 'mld' in self.ds
        assert self.ds['mld'].attrs['units'] == 'm'

    def test_sel_mld_missing_sal(self):
        """Test mld  without salinity"""
        ds_no_sal = self.ds.drop_vars('sal')
        result = ds_no_sal.oceanvars.sel_mld()
        assert result is None
        
    def test_sel_sla(self):
        """Test calculation of sla"""          
        result = self.ds.oceanvars.sel_sla()
        assert result is not None
        assert 'sla' in self.ds
        
    def test_sel_sla_from_ssh(self):
         """Test calculation of sla from ssh"""   
         ds_no_sla = self.ds.drop_vars(["sla"])
         result = ds_no_sla.oceanvars.sel_sla()
         assert result is not None
         assert 'sla' in self.ds       
        
    def test_sel_sla_single_time_step_warns(self, caplog):
        """With one time step, sla = ssh - mean(ssh) is 0: warn about it."""
        ds = self.ds.drop_vars(["sla"]).isel(time=[0])
        with caplog.at_level("WARNING", logger="armoor.oceanvars"):
            result = ds.oceanvars.sel_sla()
        np.testing.assert_allclose(result.values, 0.0)
        assert "single time step" in caplog.text

    def test_sel_sla_several_time_steps_no_warning(self, caplog):
        ds = self.ds.drop_vars(["sla"])
        with caplog.at_level("WARNING", logger="armoor.oceanvars"):
            ds.oceanvars.sel_sla()
        assert "single time step" not in caplog.text

    def test_sel_ugos(self):
       """Test calculation of ugos"""
       result = self.ds.oceanvars.sel_ugos()
       assert result is not None
       assert 'ugos' not in self.ds  # intermediate: returned, not stored
       
    def test_sel_vgos(self):
       """Test calculation of vgos"""
       result = self.ds.oceanvars.sel_vgos()
       assert result is not None
       assert 'vgos' not in self.ds  # intermediate: returned, not stored
       
    def test_sel_ugosa(self):
       """Test calculation of ugosa"""
       result = self.ds.oceanvars.sel_ugosa()
       assert result is not None
       assert 'ugosa' not in self.ds  # intermediate: returned, not stored
       
    def test_sel_vgosa(self):
       """Test calculation of vgosa"""
       result = self.ds.oceanvars.sel_vgosa()
       assert result is not None
       assert 'vgosa' not in self.ds  # intermediate: returned, not stored
       
    def test_sel_eke(self):
        """Test calculation of eke from sla"""
        result = self.ds.oceanvars.sel_eke()
        assert result is not None
        assert 'eke' in self.ds
      
    def test_sel_ke(self):
        """Test calculation of ke with u and v"""
        result = self.ds.oceanvars.sel_ke()
        assert result is not None
        assert 'ke' in self.ds   
        
    def test_sel_ke_missing_uv(self):
        """Test calculation of ke when u and v are missing"""
        ds_no_uv = self.ds.drop_vars(["u", "v"])
        result = ds_no_uv.oceanvars.sel_ke()
        assert result is None
        
    def test_sel_ke_geos(self):
       """Test calculation of ke_geos with u and v computed from ssh"""
       result = self.ds.oceanvars.sel_ke_geos()
       assert result is not None
       assert 'ke_geos' in self.ds

    def test_sel_u_mean_time_on_period_dim(self):
        """u_mean_time is the whole-window mean, on a size-1 period dim, not stored."""
        result = self.ds.oceanvars.sel_u_mean_time()
        assert result.dims == ("period", "lat", "lon")
        assert result.sizes["period"] == 1
        np.testing.assert_allclose(result.isel(period=0).values, self.u.mean(axis=0))
        assert result["period"].values[0] == self.ds.time.mean().values
        assert "u_mean_time" not in self.ds

    def test_sel_u_mean_time_from_cdir_cspeed(self):
        """u derived from cdir/cspeed (hence never stored) must still work."""
        ds = self.ds.drop_vars(["u", "v"])
        ds["cspeed"] = (("time", "lat", "lon"), np.ones_like(self.u))
        ds["cdir"] = (("time", "lat", "lon"), np.zeros_like(self.u))
        result = ds.oceanvars.sel_u_mean_time()
        np.testing.assert_allclose(result.values, 1.0)

    def test_sel_mke(self):
        """mke = 0.5 * (mean(u)**2 + mean(v)**2) over the whole window."""
        result = self.ds.oceanvars.sel_mke()
        expected = 0.5 * (self.u.mean(axis=0) ** 2 + self.v.mean(axis=0) ** 2)
        assert result.dims == ("period", "lat", "lon")
        np.testing.assert_allclose(result.isel(period=0).values, expected)
        assert "mke" in self.ds
        assert "u_mean_time" not in self.ds
        assert "v_mean_time" not in self.ds

    def test_sel_mke_geos(self):
        """mke_geos is built on the period dim from ssh-derived ugos/vgos."""
        result = self.ds.oceanvars.sel_mke_geos()
        assert result is not None
        assert result.sizes["period"] == 1
        assert "ugos_mean_time" not in self.ds

    def test_geos_intermediates_not_stored_and_computed_once(self):
        """ke_geos + mke_geos share one get_geos(ssh) call; nothing but the
        energies themselves lands in the dataset."""
        from xoa.dyn import get_geos

        with patch("xoa.dyn.get_geos", side_effect=get_geos) as mock_geos:
            self.ds.oceanvars.sel_ke_geos()
            self.ds.oceanvars.sel_mke_geos()
        assert mock_geos.call_count == 1
        assert "ke_geos" in self.ds and "mke_geos" in self.ds
        for var in ("ugos", "vgos", "ugos_mean_time", "vgos_mean_time"):
            assert var not in self.ds

    def test_geos_cache_follows_source_variable(self):
        """Replacing ssh must not reuse currents computed from the old one."""
        u_before = self.ds.oceanvars.sel_ugos()
        self.ds["ssh"] = self.ds["ssh"] * 2
        u_after = self.ds.oceanvars.sel_ugos()
        np.testing.assert_allclose(u_after.values, 2 * u_before.values)

    def test_sel_method_routing(self):
        """Test routing of the sel method"""
        # Test with temperature
        result_temp = self.ds.oceanvars.sel('temp')
        assert result_temp is not None
        np.testing.assert_array_equal(result_temp.values, self.temp)

        # Test with salinity
        result_sal = self.ds.oceanvars.sel('sal')
        assert result_sal is not None
        np.testing.assert_array_equal(result_sal.values, self.sal)

    def test_sel_unknown_variable(self):
        """Test selection of an unknown variable raises rather than silently
        returning None -- dispatched via MethodRegistry.call, see
        armoor.dispatch."""
        with pytest.raises(ArmoorError, match="Unknown ocean variable"):
            self.ds.oceanvars.sel('unknown_var')


def test_ptemp_with_negative_surface_pressure():
    """A slightly negative pressure, as in some Argo profiles, does not make xoa take the
    heights for depths"""
    ds = xr.Dataset(
        {
            "temp": ("z", [15.0, 14.0, 12.0, np.nan]),
            "sal": ("z", [35.0, 35.1, 35.2, np.nan]),
            "pres": ("z", [-0.5, 10.0, 100.0, np.nan]),
        },
        coords={"lat": 45.0, "lon": -5.0},
    )
    ptemp = OceanVars(ds).sel("ptemp")
    assert np.isfinite(ptemp.values[:3]).all()
    assert np.isnan(ptemp.values[3])
    # Potential temperature at the surface is the in situ one
    np.testing.assert_allclose(ptemp.values[0], 15.0, atol=1e-3)
    assert ptemp.values[2] < 12.0
