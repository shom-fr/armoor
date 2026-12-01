"""Unit tests for the profile selection of armoor.comp.plot.mvprofiles."""

import numpy as np
import xarray as xr

from armoor.comp.plot import _drop_empty_profiles


def test_drop_empty_profiles_keeps_ref_and_prod_paired():
    """A time step or level empty in ref or prod is dropped from both."""
    ref = xr.Dataset({"ptemp": (("time", "z"), np.ones((20, 5)))})
    prod = xr.Dataset({"ptemp": (("z", "time", "member"), np.ones((5, 20, 3)))})
    ref.ptemp[18:, :] = np.nan  # ref empty at the last two times
    prod.ptemp[:, 3, :] = np.nan  # prod empty at time 3
    prod.ptemp[4, :, :] = np.nan  # prod empty at the last level
    prod.ptemp[0, 5, 0] = np.nan  # one missing member value: time kept

    dsprod, dsref = _drop_empty_profiles(prod, ref)

    assert dsref.sizes["time"] == dsprod.sizes["time"] == 17
    assert dsref.sizes["z"] == dsprod.sizes["z"] == 4
    assert np.isnan(dsprod.ptemp.sel(member=0).isel(z=0).values).sum() == 1
