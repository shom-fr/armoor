"""Spectral comparison of products against references.

`SpectralComp` is the spectral counterpart of `armoor.comp.stats.StatsComp`:
it computes the spectral analyses (see `armoor.spectra.Spectra`) of the
product and of the reference, and compares them, in three
`xarray.DataTree` objects (``prod``, ``ref`` and ``comps``).

Unlike the statistics, the spectra are computed on the data combined over
all the colocated files of an output (see `armoor.output_spec.OutputSpec`
``spectra``), since a frequency spectrum needs the whole time series.
"""

import logging

import xarray as xr

from armoor import ArmoorError, stats
from armoor.spectra import Spectra

logger = logging.getLogger(__name__)


class SpectralComp:
    """
    Spectral comparison engine for model vs reference datasets.

    Computes the spectral analyses of the variables that both datasets
    share, and compares them: ratio of the spectra, ratio of the band
    variances and difference of the slopes. Both datasets are first masked
    where one of them is missing (see `_common_mask`), so that their spectra
    describe the same samples.

    Parameters
    ----------
    spectra : armoor.spectra.Spectra
        Spectral analysis, like `armoor.spectra.WavenumberSpectra`.
    dsprod : xarray.Dataset
        Product dataset. If it includes a ``member`` dimension, the spectra
        of the members are averaged (see `armoor.spectra.Spectra`), unlike
        the statistics of `armoor.comp.stats.StatsComp`, which average the
        members first.
    dsref : xarray.Dataset
        Reference dataset.

    Attributes
    ----------
    dtref : xarray.DataTree
        Tree holding the reference analysis (``spectrum``, ``slope`` and
        ``band_variance`` nodes, see `armoor.spectra.NODES`).
    dtprod : xarray.DataTree
        Tree holding the product analysis, with the same nodes.
    dtcomps : xarray.DataTree
        Tree holding the comparisons (``ratio``, ``band_ratio`` and
        ``slope_diff`` nodes).
    """

    def __init__(self, spectra: Spectra, dsprod: xr.Dataset, dsref: xr.Dataset):
        self.spectra = spectra
        names = spectra.select(dsref, dsprod)
        self.dsprod, self.dsref = self._common_mask(dsprod[names], dsref[names])
        self.dtref = xr.DataTree(name="ref")
        self.dtprod = xr.DataTree(name="prod")
        self.dtcomps = xr.DataTree(name="comps")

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
            raise ArmoorError(
                f"No common variable with the dimensions {self.spectra.dims} to compare"
            )
        logger.debug(
            f"Computing {self.spectra.spectral_dim} spectra of {list(self.dsref.data_vars)}"
        )
        prod = self.spectra.describe(self.dsprod)
        ref = self.spectra.describe(self.dsref)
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

    # -------------------------------------------------------------------------
    # Helpers
    # -------------------------------------------------------------------------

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

    @staticmethod
    def _ratio(prod: xr.Dataset, ref: xr.Dataset, attrs: dict) -> xr.Dataset:
        """Ratio of the product to the reference, missing where the reference is zero."""
        return (prod / ref.where(ref != 0)).assign_attrs(attrs)

    @staticmethod
    def _update_tree(tree: xr.DataTree, name: str, ds: xr.Dataset):
        """Insert dataset into a DataTree child node."""
        tree.update(xr.DataTree.from_dict({name: ds}))
