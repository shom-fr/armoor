import logging
import numpy as np
import xarray as xr

from armoor.data.datatype import DataEddies
from armoor.stats import pdf

logger = logging.getLogger(__name__)


def diag_pdf(ds: xr.Dataset) -> xr.Dataset:
    """Compute per-variable PDFs for cyclonic and anticyclonic eddies.

    Splits `ds` by `eddy_type` (anticyclones/cyclones), computes the
    PDF of each `DataEddies.data_vars` variable in each half, and merges
    the results back as `{var}_A`/`{var}_C`.

    Parameters
    ----------
    ds : xarray.Dataset
        Eddy dataset, with an `eddy_type` variable.

    Returns
    -------
    xarray.Dataset
        `ds` augmented with `{var}_A`/`{var}_C` PDF variables.
    """
    ds = ds.compute()

    dsa = ds.where(ds.eddy_type == 'anticyclone', drop=True)
    dsc = ds.where(ds.eddy_type == 'cyclone', drop=True)

    variables = [var for var in DataEddies.data_vars if var in ds.data_vars]
    if dsa.sizes['obs'] > 1:
        dsa = pdf(dsa, variables)
    else:
        logger.info('Single or no anticyclonic observation for dataset : pdf cannot be computed.')
    if dsc.sizes['obs'] > 1:
        dsc = pdf(dsc, variables)
    else:
        logger.info('Single or no cyclonic observation for dataset : pdf cannot be computed.')

    dsa = dsa.drop_vars(var for var in dsa.data_vars if 'pdf' not in var)
    dsc = dsc.drop_vars(var for var in dsc.data_vars if 'pdf' not in var)

    ds = ds.assign(
        **{
            **{
                f'{var}_A': dsa[var].assign_attrs({**dsa[var].attrs, 'eddy_type': 'anticyclone'})
                for var in dsa.data_vars
            },
            **{
                f'{var}_C': dsc[var].assign_attrs({**dsc[var].attrs, 'eddy_type': 'cyclone'})
                for var in dsc.data_vars
            },
        }
    )

    return ds


def area2radius(ds: xr.Dataset) -> xr.Dataset:
    """
    Compute the equivalent radius of the vmax contour.

    This function computes the equivalent radius of a circle whose area
    matches that enclosed by the eddy vmax contour.

    Parameters
    ----------
    ds : xarray.Dataset
        Dataset with vmax_area variable.

    Returns
    -------
    xarray.Dataset
        Dataset extended with a new vmax_radius variable.
    """
    vmax_area = ds.vmax_area
    area_units = vmax_area.attrs['units']
    if area_units == 'km2':
        units = 'km'
    elif area_units == 'm2':
        units = 'm'
    else:
        units = f'sqrt({units})'
    vmax_radius = np.sqrt(vmax_area / np.pi)
    ds['vmax_radius'] = vmax_radius.assign_attrs(
        {'comment': 'Radius of the vmax contour from vmax_area', 'units': units}
    )
    return ds


def radius2area(ds: xr.Dataset) -> xr.Dataset:
    """
    Compute the approximated area enclosed by the eddy vmax contour from the radius.

    Parameters
    ----------
    ds : xarray.Dataset
        Dataset with vmax_radius variable.

    Returns
    -------
    xarray.Dataset
        Dataset extended with a new vmax_area variable.
    """
    vmax_radius = ds.vmax_radius
    radius_units = vmax_radius.attrs['units']
    if radius_units == 'km':
        units = 'km2'
    elif radius_units == 'm':
        units = 'm2'
    else:
        units = f'({units})**2'
    vmax_area = np.pi * vmax_radius**2
    ds['vmax_area'] = vmax_area.assign_attrs(
        {'comment': 'Area of the vmax contour approx. from vmax_radius', 'units': units}
    )
    return ds


def compute_vars(ds: xr.Dataset) -> xr.Dataset:
    """Add any derivable eddy diagnostic variables missing from `ds`.

    A no-op for non-eddy datasets.

    Parameters
    ----------
    ds : xarray.Dataset
        Dataset to augment.

    Returns
    -------
    xarray.Dataset
        `ds`, with all possible derived variables.
    """
    if "vmax_area" in ds.data_vars and "vmax_radius" not in ds.data_vars:
        ds = area2radius(ds)
    if "vmax_radius" in ds.data_vars and "vmax_area" not in ds.data_vars:
        ds = radius2area(ds)
    return ds
