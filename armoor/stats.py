import logging

import numpy as np
import xarray as xr
from scipy.stats import gaussian_kde

logger = logging.getLogger(__name__)


def diff(dsprod, dsref):
    """
    Calculate the difference between reference and product datasets.

    Parameters
    ----------
    dsprod : xarray.Dataset
        Product dataset.
    dsref : xarray.Dataset
        Reference dataset.

    Returns
    -------
    xarray.Dataset
        Element-wise difference (dsref - dsprod).
    """
    return dsprod - dsref


def cdiff(dsprod, dsref, dim):
    """
    Calculate the centered difference between reference and product datasets.

    The centered difference removes the mean along the specified dimension
    from both datasets before computing the difference.

    Parameters
    ----------
    dsprod : xarray.Dataset
        Product dataset.
    dsref : xarray.Dataset
        Reference dataset.
    dim : str or list of str
        Dimension(s) along which to compute the mean.

    Returns
    -------
    xarray.Dataset
        Centered difference: (dsref - mean(dsref)) - (dsprod - mean(dsprod)).
    """
    return (dsprod - dsprod.mean(dim=dim)) - (dsref - dsref.mean(dim=dim))


def _as_dims(dim):
    """Return `dim` as a list of dimension names"""
    if dim is None:
        return []
    if isinstance(dim, str):
        return [dim]
    return list(dim)


def cell_weights(ds, name, dim, vertical=True):
    """Weights of the grid cells of a variable, for a reduction along `dim`

    The weights are the product of the layer thicknesses, when the vertical
    dimension is reduced and `vertical` is true, and of the horizontal grid
    cell sizes, along the horizontal dimensions that are reduced. They are only meaningful when
    each sample is a model grid cell: see the ``stats_weighted`` attribute of
    `armoor.comp.comparison.Comparison` and `armoor.data.datatype.DataType`.

    Parameters
    ----------
    ds : xarray.Dataset
        Dataset of the variable. Its "depth" variable is used for the layer
        thicknesses when it is not a coordinate of the variable.
    name : str
        Name of the variable.
    dim : str or list of str
        Dimensions of the reduction.
    vertical : bool
        Weight the vertical dimension. It must not be once the data are
        regridded vertically (see `armoor.interp.VINTERP_ATTR`): the layers
        are then interpolation levels, not model cells.

    Returns
    -------
    xarray.DataArray or None
        None when no dimension of the reduction is weighted, or when the
        weights cannot be computed (no depth, points instead of a grid...):
        the reduction is then not weighted.
    """
    from xoa import coords as xcoords
    from xoa import grid as xgrid
    from xoa.exceptions import XoaError

    da = ds[name]
    # A dimension of one element has a constant weight: it is not weighted,
    # and its cell size could not be computed anyway.
    dims = [d for d in _as_dims(dim) if da.sizes.get(d, 0) > 1]
    if (
        "depth" in ds.variables
        and "depth" not in da.coords
        and set(ds["depth"].dims) <= set(da.dims)
    ):
        da = da.assign_coords(depth=ds["depth"])

    parts = []
    zdim = xcoords.get_zdim(da, errors="ignore")
    if vertical and zdim is not None and zdim in dims:
        try:
            dz = xgrid.get_dz(da, errors="ignore")
        except (XoaError, ValueError) as e:
            logger.debug("%s: %s", name, e)
            dz = None
        if dz is None:
            logger.debug("%s: no layer thicknesses, the vertical is not weighted", name)
        else:
            parts.append(dz)
    xdim = xcoords.get_xdim(da, errors="ignore")
    ydim = xcoords.get_ydim(da, errors="ignore")
    hdims = [d for d in (xdim, ydim) if d is not None and d in dims]
    if hdims:
        try:
            dx, dy = xgrid.get_dx_dy(da)
        except (XoaError, ValueError) as e:
            logger.debug("%s: no horizontal grid, the horizontal is not weighted: %s", name, e)
        else:
            parts.extend(res for d, res in ((xdim, dx), (ydim, dy)) if d in hdims)
    if not parts:
        return None

    weights = parts[0]
    for part in parts[1:]:
        weights = weights * part
    weights = weights.reset_coords(drop=True)
    if not bool(np.isfinite(weights).all()) or not bool((weights >= 0).all()):
        logger.debug("%s: invalid cell weights, the reduction is not weighted", name)
        return None
    return weights


def _reduce(ds, dim, func, weighted, grid=None, vertical=True):
    """Reduce each variable of `ds` with `func`, weighted by `cell_weights` or not

    Parameters
    ----------
    ds : xarray.Dataset
    dim : str or list of str or None
        None reduces all the dimensions.
    func : {"mean", "std"}
    weighted : bool
    grid : xarray.Dataset, optional
        Dataset to take the cell weights from, when the variables of `ds`
        have lost their coordinates (a difference for instance). Defaults to
        `ds`.
    vertical : bool
        Weight the vertical dimension (see `cell_weights`).
    """
    if not weighted:
        return getattr(ds, func)(dim=dim)
    grid = ds if grid is None else grid
    out = {}
    for name, da in ds.data_vars.items():
        vdims = list(da.dims) if dim is None else [d for d in _as_dims(dim) if d in da.dims]
        weights = None
        if name in grid.variables and vdims:
            weights = cell_weights(grid, name, vdims, vertical=vertical)
        if weights is None:
            out[name] = getattr(da, func)(dim=vdims)
        else:
            out[name] = getattr(da.weighted(weights), func)(dim=vdims)
    # Same attributes as an unweighted reduction (armoor sets keep_attrs)
    attrs = ds.attrs if xr.get_options()["keep_attrs"] is True else {}
    return xr.Dataset(out, attrs=attrs)


def mean(ds, dim, weighted=False, grid=None, vertical=True):
    """
    Calculate the mean of a dataset along specified dimension(s).

    Parameters
    ----------
    ds : xarray.Dataset
        Input dataset.
    dim : str or list of str
        Dimension(s) along which to compute the mean.
    weighted : bool
        Weight each sample by the size of its grid cell (see
        `cell_weights`).
    grid : xarray.Dataset, optional
        Dataset to take the cell weights from (defaults to `ds`).
    vertical : bool
        Weight the vertical dimension (see `cell_weights`).

    Returns
    -------
    xarray.Dataset
        Dataset with mean values along the specified dimension(s).
    """
    return _reduce(ds, dim, "mean", weighted, grid=grid, vertical=vertical)


def std(ds, dim, weighted=False, grid=None, vertical=True):
    """
    Calculate the standard deviation of a dataset along specified dimension(s).

    Parameters
    ----------
    ds : xarray.Dataset
        Input dataset.
    dim : str or list of str
        Dimension(s) along which to compute the standard deviation.
    weighted : bool
        Weight each sample by the size of its grid cell (see
        `cell_weights`).
    grid : xarray.Dataset, optional
        Dataset to take the cell weights from (defaults to `ds`).
    vertical : bool
        Weight the vertical dimension (see `cell_weights`).

    Returns
    -------
    xarray.Dataset
        Dataset with standard deviation values along the specified dimension(s).
    """
    return _reduce(ds, dim, "std", weighted, grid=grid, vertical=vertical)


def common_mask(dsprod, dsref):
    """Mask the samples that are missing in one of the datasets in the other one

    The statistics of each dataset then describe the same samples as the
    comparison metrics (bias, rms, correlation). Only the variables of both
    datasets that have the same dimensions and coordinates are masked.

    Parameters
    ----------
    dsprod : xarray.Dataset
        Product dataset.
    dsref : xarray.Dataset
        Reference dataset.

    Returns
    -------
    tuple of xarray.Dataset
        The masked product and reference datasets.
    """
    dsprod = dsprod.copy()
    dsref = dsref.copy()
    for name in dsprod.data_vars:
        if name not in dsref.data_vars:
            continue
        prod, ref = dsprod[name], dsref[name]
        if set(prod.dims) != set(ref.dims):
            continue
        try:
            xr.align(prod, ref, join="exact")
        except ValueError:
            logger.debug("%s: coordinates differ, no common mask", name)
            continue
        valid = prod.notnull() & ref.notnull()
        dsprod[name] = prod.where(valid)
        dsref[name] = ref.where(valid)
    return dsprod, dsref


def bias(dsprod, dsref, dim):
    """
    Calculate the bias between reference and product datasets.

    The bias is the mean difference between the reference and product datasets
    along the specified dimension(s).

    Parameters
    ----------
    dsprod : xarray.Dataset
        Product dataset.
    dsref : xarray.Dataset
        Reference dataset.
    dim : str or list of str
        Dimension(s) along which to compute the mean.

    Returns
    -------
    xarray.Dataset
        Mean bias (mean of dsref - dsprod along dim).
    """
    return (dsprod - dsref).mean(dim=dim)


def rms(dsprod, dsref, dim, weighted=False, vertical=True):
    """
    Calculate the root mean square difference between reference and product datasets.

    Parameters
    ----------
    dsprod : xarray.Dataset
        Product dataset.
    dsref : xarray.Dataset
        Reference dataset.
    dim : str or list of str
        Dimension(s) along which to compute the RMS.
    weighted : bool
        Weight each sample by the size of its grid cell, taken from
        `dsprod` (see `cell_weights`).
    vertical : bool
        Weight the vertical dimension (see `cell_weights`).

    Returns
    -------
    xarray.Dataset
        Root mean square of the difference.
    """
    if not weighted:
        return _xoa_rms(dsprod, dsref, dim)
    return np.sqrt(mean((dsprod - dsref) ** 2, dim, weighted=True, grid=dsprod, vertical=vertical))


def crms(dsprod, dsref, dim):
    """
    Calculate the centered root mean square difference between datasets.

    The centered RMS removes the mean bias before computing the RMS,
    measuring the variability difference independent of the mean bias.

    Parameters
    ----------
    dsprod : xarray.Dataset
        Product dataset.
    dsref : xarray.Dataset
        Reference dataset.
    dim : str or list of str
        Dimension(s) along which to compute the centered RMS.

    Returns
    -------
    xarray.Dataset
        Centered root mean square difference.
    """
    return _xoa_rms(dsprod - dsprod.mean(dim=dim), dsref - dsref.mean(dim=dim), dim)


def _xoa_rms(dsprod, dsref, dim):
    """Call :func:`xoa.stats.rms` on a data array or on each variable of a dataset

    xoa names its result ``rms``: the names of the product are kept instead.
    """
    from xoa.stats import rms as xrms

    if isinstance(dsprod, xr.Dataset):
        names = [name for name in dsprod.data_vars if name in dsref.data_vars]
        return xr.Dataset(
            {name: xrms(dsprod[name], dsref[name], dim=dim).rename(name) for name in names}
        )
    return xrms(dsprod, dsref, dim=dim).rename(dsprod.name)


def corr(dsprod, dsref, dim, min_count=3, weighted=False, vertical=True):
    """
    Calculate the Pearson correlation between reference and product datasets.

    Only the samples that are valid in both datasets are used, and the
    correlation is missing where a dataset is constant or where there are
    fewer than `min_count` of them: with two samples, it is always 1 or -1.

    Parameters
    ----------
    dsprod : xarray.Dataset
        Product dataset.
    dsref : xarray.Dataset
        Reference dataset.
    dim : str or list of str
        Dimension(s) along which to compute the correlation.
    min_count : int
        Minimal number of samples that are valid in both datasets.
    weighted : bool
        Weight each sample by the size of its grid cell, taken from
        `dsprod` (see `cell_weights`).
    vertical : bool
        Weight the vertical dimension (see `cell_weights`).

    Returns
    -------
    xarray.Dataset
        Correlation of the variables that are in both datasets.
    """
    out = {}
    for var in dsprod.data_vars:
        if var not in dsref:
            continue
        count = (dsprod[var].notnull() & dsref[var].notnull()).sum(dim=dim)
        weights = None
        if weighted:
            vdims = [d for d in _as_dims(dim) if d in dsprod[var].dims]
            weights = cell_weights(dsprod, var, vdims, vertical=vertical)
        out[var] = xr.corr(dsprod[var], dsref[var], dim=dim, weights=weights).where(
            count >= min_count
        )
    return xr.Dataset(out)


def pdf(ds, vars):
    """
    Calculate the probability density function of a variable.

    Parameters
    ----------
    ds : xarray.Dataset
        Product dataset.
    vars : str or list of str
        Variable(s) for which to compute the PDF.

    Returns
    -------
    xarray.Dataset
        Dataset with new probability density function variable(s) (format pdf_{var}).
    """
    if isinstance(vars, str):
        vars = [vars]
    for var in vars:
        kde = gaussian_kde(ds[var])
        bins = np.linspace(0, max(ds[var]).values, 100)
        pdf_values = kde.pdf(bins)
        ds[f'{var}_pdf'] = xr.DataArray(pdf_values, dims=['pdf_bins'], attrs=ds[var].attrs)
        ds[f'{var}_pdf_bins'] = xr.DataArray(
            bins, dims=['pdf_bins'], attrs={'info': f'bins used to calculate pdf for {var}'}
        )
    return ds
