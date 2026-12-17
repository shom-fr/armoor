"""Spectral analysis of datasets, shared by armoor-data and armoor-comp.

`Spectra` computes the power spectral densities of the variables of a
dataset, their slopes and their variance in bands of scales (the `NODES`).
The two concrete classes only differ by the spectral dimension and by their
defaults:

- `WavenumberSpectra`: isotropic wavenumber spectra of horizontal fields,
  averaged over time;
- `FrequencySpectra`: frequency spectra of time series, with the Welch
  method.

`get_spectra` gives the one of an output, whose `armoor.output_spec.OutputSpec`
names the spectral dimension in ``spectra``. The spectra of a product are
compared to those of a reference by `armoor.comp.spectra.SpectralComp`.

The computation itself lives in `xoa.spectral`.
"""

import logging
from typing import ClassVar

import xarray as xr

from armoor import ArmoorError

logger = logging.getLogger(__name__)

#: Datasets of a spectral analysis, and the nodes of its trees
NODES = ("spectrum", "slope", "band_variance")

_REGISTRY = {}  # spectral dimension -> Spectra subclass


def _xspectral():
    """Import `xoa.spectral`, which needs a recent version of xoa."""
    try:
        from xoa import spectral
    except ImportError as exc:
        raise ArmoorError("Spectral outputs need a version of xoa with xoa.spectral") from exc
    return spectral


class Spectra:
    """
    Spectral analysis of the variables of a dataset.

    Computes the spectra of the variables that have the dimensions `dims`,
    their slopes over `slope_range` and their variance in `bands`.

    The spectra are computed over the time interval of the dataset: the
    outputs make one dataset per interval (``trange_seq``), or one for the
    whole window (``tbound``), see `armoor.output_spec.OutputSpec`
    ``spectra``.

    The spectra of the members of a dataset (e.g. the model points matched
    with an observation) are averaged, and so are those of the levels of a
    vertical interval (``vrange``, or the native levels when the dataset is
    not split into levels): the average of the spectra is the energy at
    each scale, whereas the spectrum of the average lacks the energy of the
    spread between the members or the levels, at small scales and high
    frequencies. The levels outside the interval, masked, are ignored. A
    single level (``vlevel``) is kept as is.

    Subclasses set the class attributes and implement `spectrum`. They are
    registered under their `spectral_dim` (see `get_spectra`).

    Parameters
    ----------
    bands : dict, optional
        Bands of the variance, as names mapped to ``(min, max)`` in the
        units of the spectral coordinate, None meaning unbounded. They
        default to the `bands` of the class.
    slope_range : tuple, optional
        ``(min, max)`` range of the slope fits, which defaults to the
        `slope_range` of the class.
    variables : list, optional
        Variables whose spectra are computed, all of those with the
        spectral dimensions by default.
    """

    #: Dimension of the spectra
    spectral_dim = None
    #: Dimensions that the variables need to have a spectrum
    dims = ()
    #: Default bands of the variance
    bands: ClassVar[dict] = {}
    #: Default range of the slope fits
    slope_range = (None, None)
    #: Names of the output parameters (see armoor/cli/data.ini and comp.ini)
    #: passed to the constructor by `from_output`
    options = ()
    #: Variables that are never analysed, like the depth of the layers
    excluded = ("depth",)

    def __init_subclass__(cls, **kwargs):
        """Register `cls` under its `spectral_dim`."""
        super().__init_subclass__(**kwargs)
        if cls.spectral_dim is not None:
            _REGISTRY[cls.spectral_dim] = cls

    def __init__(
        self,
        bands: dict | None = None,
        slope_range: tuple | None = None,
        variables: list | None = None,
    ):
        self.bands = dict(bands or type(self).bands)
        self.slope_range = tuple(slope_range or type(self).slope_range)
        self.variables = tuple(variables or ())

    @classmethod
    def from_output(cls, oparams: dict | None = None, **kwargs) -> "Spectra":
        """
        Create the analysis of an output.

        Parameters
        ----------
        oparams : dict, optional
            Output configuration: its `options` that are set (e.g.
            ``segment``) are passed to the constructor, the others are
            ignored.
        **kwargs
            Passed to the constructor.

        Returns
        -------
        Spectra
        """
        oparams = oparams or {}
        kwargs.update({key: oparams[key] for key in cls.options if oparams.get(key) is not None})
        return cls(**kwargs)

    # -------------------------------------------------------------------------
    # Main execution
    # -------------------------------------------------------------------------

    def select(self, ds: xr.Dataset, *others: xr.Dataset) -> list[str]:
        """
        Names of the variables to analyse.

        Parameters
        ----------
        ds : xarray.Dataset
        *others : xarray.Dataset
            Datasets that the variables must also be in, with the spectral
            dimensions, like a reference.

        Returns
        -------
        list of str
            The variables of `ds` and `others` that have the spectral
            dimensions, restricted to `variables` if set.
        """
        return [
            name
            for name in ds.data_vars
            if name not in self.excluded
            and (not self.variables or name in self.variables)
            and all(
                name in dso.data_vars and set(self.dims) <= set(dso[name].dims)
                for dso in (ds, *others)
            )
        ]

    def check(self, ds: xr.Dataset) -> str | None:
        """
        Check that a dataset has enough points for a spectrum.

        A time interval may hold a single sample, like the first one of a
        mooring that starts at its end.

        Parameters
        ----------
        ds : xarray.Dataset

        Returns
        -------
        str or None
            Why the dataset has no spectrum, or None if it has one.
        """
        for dim in self.dims:
            if (size := ds.sizes.get(dim, 0)) < 2:
                return f"{size} point(s) along {dim}"
        return None

    def compute(self, ds: xr.Dataset) -> dict[str, xr.Dataset]:
        """
        Spectral analysis of the variables of a dataset that suit it.

        Parameters
        ----------
        ds : xarray.Dataset

        Returns
        -------
        dict
            See `describe`.

        Raises
        ------
        ArmoorError
            If no variable has the dimensions of the spectra.
        """
        names = self.select(ds)
        if not names:
            raise ArmoorError(f"No variable with the dimensions {self.dims} to analyse")
        logger.debug(f"Computing {self.spectral_dim} spectra of {names}")
        return self.describe(ds[names])

    def describe(self, ds: xr.Dataset) -> dict[str, xr.Dataset]:
        """
        Compute the spectra of a dataset, their slope and band variances.

        Parameters
        ----------
        ds : xarray.Dataset
            Dataset whose variables all have the spectral dimensions.

        Returns
        -------
        dict
            ``spectrum``, ``slope`` and ``band_variance`` datasets, with the
            attributes of `ds` (like ``data_name``) and its ``lon`` and
            ``lat`` coordinates, for the minimaps of the plots. The slopes
            hold the range of their fit in their ``kmin`` and ``kmax``
            attributes (see `xoa.spectral.spectral_slope`).
        """
        xspectral = _xspectral()
        spec = self._mean_spectra(self.spectrum(ds)).compute()
        kmin, kmax = self.slope_range
        out = {
            "spectrum": spec,
            "slope": xspectral.spectral_slope(spec, kmin=kmin, kmax=kmax, dim=self.spectral_dim),
            "band_variance": xspectral.band_variance(spec, self.bands, dim=self.spectral_dim),
        }
        return {
            name: self._keep_location(dso, ds).assign_attrs(ds.attrs) for name, dso in out.items()
        }

    def spectrum(self, ds: xr.Dataset) -> xr.Dataset:
        """Spectra of the variables of a dataset, along `spectral_dim`."""
        raise NotImplementedError

    # -------------------------------------------------------------------------
    # Helpers
    # -------------------------------------------------------------------------

    @staticmethod
    def _mean_spectra(ds: xr.Dataset) -> xr.Dataset:
        """Average the spectra over the members and the levels of a vertical interval.

        A single level is kept. The missing spectra, like those of the levels
        masked outside a vertical interval, are ignored. Lon/lat are kept as
        (averaged) coordinates.
        """
        dims = [d for d in ("member",) if d in ds.dims]
        if ds.sizes.get("z", 1) > 1:
            dims.append("z")
        if not dims:
            return ds
        logger.info(f"Averaging the spectra across the {dims} dimensions.")
        coords = [c for c in ("lon", "lat") if c in ds.coords]
        return ds.reset_coords(coords).mean(dim=dims, keep_attrs=True).set_coords(coords)

    @staticmethod
    def _keep_location(dso: xr.Dataset, ds: xr.Dataset) -> xr.Dataset:
        """Add the lon/lat coordinates of `ds` that `dso` lost, averaged like it."""
        coords = {
            c: ds[c].mean([d for d in ("member", "z") if d in ds[c].dims and d not in dso.dims])
            for c in ("lon", "lat")
            if c in ds.coords and c not in dso.coords
        }
        return dso.assign_coords(coords) if coords else dso


class WavenumberSpectra(Spectra):
    """Isotropic wavenumber spectra of horizontal fields, averaged over time.

    The wavenumbers are in cycles per km. The spectra are prewhitened and
    tapered along the coasts (see `xoa.spectral.wavenumber_spectrum`), so
    that the land does not hide the slopes of steep spectra. The default
    bands separate the large scales, the mesoscale resolved by gridded
    altimetry, and the small scales, below its effective resolution.
    """

    spectral_dim = "wavenumber"
    dims = ("y", "x")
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


class FrequencySpectra(Spectra):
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
        Passed to `Spectra`.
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

    def __init__(self, segment=None, **kwargs):
        super().__init__(**kwargs)
        self.segment = segment

    def spectrum(self, ds: xr.Dataset) -> xr.Dataset:
        """Welch spectra along time, over segments of `segment`."""
        return _xspectral().frequency_spectrum(
            ds, dim="time", nperseg=self.segment, min_valid=self.min_valid
        )


def get_spectra(spectral_dim: str, oparams: dict | None = None, **kwargs) -> Spectra:
    """
    Get the spectral analysis of an output.

    Parameters
    ----------
    spectral_dim : str
        Dimension of the spectra, ``"wavenumber"`` or ``"frequency"`` (see
        `armoor.output_spec.OutputSpec` ``spectra``).
    oparams : dict, optional
        Output configuration, see `Spectra.from_output`.
    **kwargs
        Passed to the constructor, like ``variables``.

    Returns
    -------
    Spectra

    Raises
    ------
    ArmoorError
        If no analysis is along `spectral_dim`.
    """
    try:
        cls = _REGISTRY[spectral_dim]
    except KeyError:
        raise ArmoorError(
            f"No spectra along {spectral_dim!r}: only along {sorted(_REGISTRY)}"
        ) from None
    return cls.from_output(oparams, **kwargs)


def read_spectra(tree: xr.DataTree) -> dict[str, xr.Dataset]:
    """
    Datasets of a spectral analysis stored in a tree.

    Parameters
    ----------
    tree : xarray.DataTree
        Tree whose children are the `NODES`.

    Returns
    -------
    dict
        The `NODES` mapped to their dataset.
    """
    return {name: tree[name].to_dataset() for name in NODES}
