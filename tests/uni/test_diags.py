"""Unit tests for armoor.diags.eddies."""
import numpy as np
import xarray as xr

from armoor.diags.eddies import diag_pdf, area2radius, compute_vars


# ---------------------------------------------------------------------------
# Eddies
# ---------------------------------------------------------------------------

def test_area2radius():
    ds = xr.Dataset({"vmax_area": ("obs", [np.pi, 4 * np.pi], {'units':'m2'})})
    ds = area2radius(ds)

    np.testing.assert_allclose(ds["vmax_radius"], [1.0, 2.0])
    assert ds["vmax_radius"].attrs["units"] == "m"
    
def test_diag_pdf():
    ds = xr.Dataset(
        data_vars={
            "vmax_area": ("obs", [1, 2], {'units':'m2'}),
            "eddy_type": ("obs", ['anticyclone', 'anticyclone']),
            }
        )
    ds = diag_pdf(ds)
    assert "vmax_area_pdf_bins_A" and "vmax_area_pdf_A" in ds.data_vars
    assert ds.vmax_area_pdf_bins_A.sizes['pdf_bins']==100
    assert ds.vmax_area_pdf_A.sizes['pdf_bins']==100
    assert all(ds.vmax_area_pdf_A)>=0
    assert all(ds.vmax_area_pdf_bins_A == np.linspace(0,2,100))==True

class TestComputeVars:

    def test_compute_vars_adds_radius(self):
        ds = xr.Dataset(
            {
                "vmax_area": ("obs", [np.pi], {'units':'m2'}),
            }
        )
        ds = compute_vars(ds)

        assert "vmax_radius" in ds
        np.testing.assert_allclose(ds["vmax_radius"], [1.0])

    def test_compute_vars_keeps_existing_radius(self):
        ds = xr.Dataset(
            {
                "vmax_area": ("obs", [np.pi], {'units':'m2'}),
                "vmax_radius": ("obs", [42.0], {'units':'m'}),
            }
        )
        ds = compute_vars(ds)

        np.testing.assert_allclose(ds["vmax_radius"], [42.0])
