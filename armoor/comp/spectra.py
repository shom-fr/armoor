"""Spectral comparison of products against references.

`SpectralComp` is the spectral counterpart of `armoor.comp.stats.StatsComp`:
it computes the power spectral densities of the product and of the
reference, their slopes and their variance in bands of scales, and compares
them, in three `xarray.DataTree` objects (``prod``, ``ref`` and ``comps``).

Unlike the statistics, the spectra are computed on the data combined over
all the colocated files of an output (see `armoor.output_spec.OutputSpec`
``spectra``), since a frequency spectrum needs the whole time series.

The two concrete classes only differ by the spectral dimension and by their
defaults:

- `WavenumberSpectralComp`: isotropic wavenumber spectra of horizontal
  fields, like the sea surface height of a model and of altimetry, averaged
  over time (see `armoor.comp.comparison.CompAlti`);
- `FrequencySpectralComp`: frequency spectra of time series, like those of
  moorings (see `armoor.comp.comparison.CompMooring`).

The computation itself lives in `xoa.spectral`.
"""

import logging
from typing import ClassVar

import numpy as np
import pandas as pd
import xarray as xr

from armoor import ArmoorError, stats

logger = logging.getLogger(__name__)


def _xspectral():
    """Import `xoa.spectral`, which needs a recent version of xoa."""
    try:
        from xoa import spectral
    except ImportError as exc:
        raise ArmoorError("Spectral outputs need a version of xoa with xoa.spectral") from exc
    return spectral


class SpectralComp:
    """
    Spectral comparison engine for model vs reference datasets.

    Computes the spectra of the variables that both datasets share, their
    slopes over `slope_range` and their variance in `bands`, and compares
    them: ratio of the spectra, ratio of the band variances and difference
    of the slopes. Both datasets are first masked where one of them is
    missing (see `_common_mask`), so that their spectra describe the same
    samples.

    The spectra of the product members (e.g. the model points matched with
    an observation) are averaged: the average of the spectra is the energy
    at each scale, whereas the spectrum of the average lacks the energy of
    the spread between the members, at small scales and high frequencies.

    Subclasses set the class attributes and implement `spectrum`.

    Parameters
    ----------
    dsprod : xarray.Dataset
        Product dataset. If it includes a ``member`` dimension, the spectra
        of the members are averaged, unlike the statistics of
        `armoor.comp.stats.StatsComp`, which average the members first.
    dsref : xarray.Dataset
        Reference dataset.
    bands : dict, optional
        Bands of the variance, as names mapped to ``(min, max)`` in the
        units of the spectral coordinate, None meaning unbounded. They
        default to the `bands` of the class.
    slope_range : tuple, optional
        ``(min, max)`` range of the slope fits, which defaults to the
        `slope_range` of the class.

    Attributes
    ----------
    dtref : xarray.DataTree
        Tree holding the reference spectra (``spectrum``, ``slope`` and
        ``band_variance`` nodes).
    dtprod : xarray.DataTree
        Tree holding the product spectra, with the same nodes.
    dtcomps : xarray.DataTree
        Tree holding the comparisons (``ratio``, ``band_ratio`` and
        ``slope_diff`` nodes).
    """

    #: Dimension of the spectra
    spectral_dim = None
    #: Dimensions that the variables need to have a spectrum
    dims = ()
    #: Variables whose spectra are computed, all the common ones when empty
    variables = ()
    #: Default bands of the variance
    bands: ClassVar[dict] = {}
    #: Default range of the slope fits
    slope_range = (None, None)
    #: Names of the output parameters (see armoor/cli/comp.ini) passed to
    #: the constructor
    options = ()

    def __init__(
        self,
        dsprod: xr.Dataset,
        dsref: xr.Dataset,
        bands: dict | None = None,
        slope_range: tuple | None = None,
    ):
        self.bands = dict(bands or type(self).bands)
        self.slope_range = tuple(slope_range or type(self).slope_range)
        self.dsprod, self.dsref = self._common_mask(*self._select(dsprod, dsref))
        self.dtref = xr.DataTree(name="ref")
        self.dtprod = xr.DataTree(name="prod")
        self.dtcomps = xr.DataTree(name="comps")

    # -------------------------------------------------------------------------
    # Main execution
    # -------------------------------------------------------------------------

    def compute(self) -> tuple[xr.DataTree, xr.DataTree, xr.DataTree]:
        """
        Run the spectral comparison.

        Returns
        -------
        tuple
            (product_tree, reference_tree, comparison_tree)

        Raises
        ------
        ArmoorError
            If the datasets share no variable with the dimensions of the
            spectra.
        """
        if not self.dsref.data_vars:
            raise ArmoorError(f"No common variable with the dimensions {self.dims} to compare")
        logger.debug(f"Computing {self.spectral_dim} spectra of {list(self.dsref.data_vars)}")
        prod = self.describe(self.dsprod)
        ref = self.describe(self.dsref)
        for name in prod:
            self._update_tree(self.dtprod, name, prod[name])
            self._update_tree(self.dtref, name, ref[name])

        attrs = self.dsprod.attrs
        self._update_tree(
            self.dtcomps, "ratio", self._ratio(prod["spectrum"], ref["spectrum"], attrs)
        )
        self._update_tree(
            self.dtcomps,
            "band_ratio",
            self._ratio(prod["band_variance"], ref["band_variance"], attrs),
        )
        slope_diff = (prod["slope"] - ref["slope"]).assign_attrs(attrs)
        self._update_tree(self.dtcomps, "slope_diff", slope_diff)
        return self.dtprod, self.dtref, self.dtcomps

    def describe(self, ds: xr.Dataset) -> dict[str, xr.Dataset]:
        """
        Compute the spectra of a dataset, their slope and band variances.

        Parameters
        ----------
        ds : xarray.Dataset

        Returns
        -------
        dict
            ``spectrum``, ``slope`` and ``band_variance`` datasets, with the
            attributes of `ds` (like ``data_name``) and its ``lon`` and
            ``lat`` coordinates, for the minimaps of the plots. The
            variables of the spectra keep the units of the data in their
            ``data_units`` attribute.
        """
        xspectral = _xspectral()
        spec = self._mean_members(self.spectrum(ds)).compute()
        kmin, kmax = self.slope_range
        out = {
            "spectrum": spec,
            "slope": xspectral.spectral_slope(spec, kmin=kmin, kmax=kmax, dim=self.spectral_dim),
            "band_variance": xspectral.band_variance(spec, self.bands, dim=self.spectral_dim),
        }
        for name, dso in out.items():
            out[name] = self._keep_location(dso, ds).assign_attrs(ds.attrs)
        for var, da in out["spectrum"].data_vars.items():
            if "units" in ds[var].attrs:
                da.attrs["data_units"] = ds[var].attrs["units"]
        out["slope"].attrs.update(slope_min=_attr(kmin), slope_max=_attr(kmax))
        return out

    def spectrum(self, ds: xr.Dataset) -> xr.Dataset:
        """Spectra of the variables of a dataset, along `spectral_dim`."""
        raise NotImplementedError

    # -------------------------------------------------------------------------
    # Helpers
    # -------------------------------------------------------------------------

    @staticmethod
    def _mean_members(ds: xr.Dataset) -> xr.Dataset:
        """Average over the members, keeping lon/lat as (averaged) coordinates."""
        if "member" not in ds.dims:
            return ds
        logger.info("Averaging the spectra across the 'member' dimension.")
        coords = [c for c in ("lon", "lat") if c in ds.coords]
        return ds.reset_coords(coords).mean(dim="member", keep_attrs=True).set_coords(coords)

    @staticmethod
    def _common_mask(dsprod: xr.Dataset, dsref: xr.Dataset) -> tuple[xr.Dataset, xr.Dataset]:
        """Mask the samples missing in one dataset in the other one.

        With members, each member of the product is masked where the
        reference is missing, and the reference where all the members are
        missing. Without them, see `armoor.stats.common_mask`.
        """
        if "member" not in dsprod.dims:
            return stats.common_mask(dsprod, dsref)
        dsprod, dsref = dsprod.copy(), dsref.copy()
        for name in dsref.data_vars:
            prod, ref = dsprod[name], dsref[name]
            dsprod[name] = prod.where(ref.notnull())
            if "member" in prod.dims:
                dsref[name] = ref.where(prod.notnull().any("member"))
        return dsprod, dsref

    def _select(self, dsprod: xr.Dataset, dsref: xr.Dataset) -> tuple[xr.Dataset, xr.Dataset]:
        """Keep the variables of both datasets that have the spectral dimensions."""
        names = [
            name
            for name, da in dsref.data_vars.items()
            if name in dsprod.data_vars
            and set(self.dims) <= set(da.dims)
            and set(self.dims) <= set(dsprod[name].dims)
            and (not self.variables or name in self.variables)
        ]
        return dsprod[names], dsref[names]

    @staticmethod
    def _keep_location(dso: xr.Dataset, ds: xr.Dataset) -> xr.Dataset:
        """Add the lon/lat coordinates of `ds` that `dso` lost."""
        coords = {
            c: ds[c].mean("member") if "member" in ds[c].dims else ds[c]
            for c in ("lon", "lat")
            if c in ds.coords and c not in dso.coords
        }
        return dso.assign_coords(coords) if coords else dso

    @staticmethod
    def _ratio(prod: xr.Dataset, ref: xr.Dataset, attrs: dict) -> xr.Dataset:
        """Ratio of the product to the reference, missing where the reference is zero."""
        return (prod / ref.where(ref != 0)).assign_attrs(attrs)

    @staticmethod
    def _update_tree(tree: xr.DataTree, name: str, ds: xr.Dataset):
        """Insert dataset into a DataTree child node."""
        tree.update(xr.DataTree.from_dict({name: ds}))


def _attr(value):
    """A netcdf/zarr friendly attribute value: NaN for None."""
    return np.nan if value is None else float(value)


class WavenumberSpectralComp(SpectralComp):
    """Isotropic wavenumber spectra of horizontal fields, averaged over time.

    The wavenumbers are in cycles per km. The spectra are prewhitened and
    tapered along the coasts (see `xoa.spectral.wavenumber_spectrum`), so
    that the land does not hide the slopes of steep spectra. The default
    bands separate the large scales, the mesoscale resolved by gridded
    altimetry, and the small scales, below its effective resolution.
    """

    spectral_dim = "wavenumber"
    dims = ("y", "x")
    variables = ("ssh", "sla")
    bands: ClassVar[dict] = {
        "large": (None, 1 / 300),
        "meso": (1 / 300, 1 / 100),
        "small": (1 / 100, None),
    }
    slope_range = (1 / 300, 1 / 100)

    def spectrum(self, ds: xr.Dataset) -> xr.Dataset:
        """Isotropic spectra, averaged over the other dimensions like time."""
        spec = _xspectral().wavenumber_spectrum(ds, xdim="x", ydim="y")
        others = [d for d in spec.dims if d not in (self.spectral_dim, "z")]
        return spec.mean(others, keep_attrs=True) if others else spec


class FrequencySpectralComp(SpectralComp):
    """Frequency spectra of time series, with the Welch method.

    The frequencies are in cycles per day. The default bands are the
    subtidal, diurnal, semidiurnal and higher frequencies.

    Parameters
    ----------
    segment : str, optional
        Length of the Welch segments, like ``"15D"``: shorter segments give
        smoother spectra, with a coarser resolution. The whole time series
        is used by default.
    **kwargs
        Passed to `SpectralComp`.
    """

    spectral_dim = "frequency"
    dims = ("time",)
    bands: ClassVar[dict] = {
        "subtidal": (None, 0.8),
        "diurnal": (0.8, 1.2),
        "semidiurnal": (1.7, 2.2),
        "high": (2.2, None),
    }
    slope_range = (2.5, None)
    options = ("segment",)

    #: Minimal fraction of valid data in a segment
    min_valid = 0.5

    def __init__(self, dsprod: xr.Dataset, dsref: xr.Dataset, segment=None, **kwargs):
        super().__init__(dsprod, dsref, **kwargs)
        self.segment = segment

    def spectrum(self, ds: xr.Dataset) -> xr.Dataset:
        """Welch spectra along time."""
        return _xspectral().frequency_spectrum(
            ds, dim="time", nperseg=self._nperseg(ds), min_valid=self.min_valid
        )

    def _nperseg(self, ds: xr.Dataset) -> int | None:
        """Number of time steps of the segments, or None for the whole series."""
        if self.segment is None:
            return None
        step = pd.Timedelta(np.diff(ds.time.values).min())
        nperseg = int(pd.Timedelta(self.segment) / step)
        if nperseg < 2:
            raise ArmoorError(f"Segments of {self.segment} are shorter than two time steps")
        return nperseg
