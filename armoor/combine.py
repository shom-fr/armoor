"""Combine the datasets of an output group into one

Shared by the output stages of ``armoor-comp-*`` (`armoor.comp.output`) and
``armoor-data`` (`armoor.data.output`): the files of a group are combined
along the dimensions declared by `armoor.output_spec.OutputSpec.concat_along`.
"""

import logging
from collections import defaultdict

import numpy as np
import pandas as pd
import xarray as xr

from armoor import ArmoorError
from armoor.ranges import PERIOD_DIM

logger = logging.getLogger(__name__)

GROUP_SUFFIX = "__armoor_grp"
"""Suffix appended by `concat_then_merge` to dim/coord names of a minor
signature-group (e.g. mld) to avoid colliding with the dominant group's
names of the same size mismatch."""


def combine(datasets, along=(), keep_unmerged=False):
    """Combine the datasets of an output group

    Parameters
    ----------
    datasets: list of xarray.Dataset
        Datasets of the group, one per input file.
    along: sequence of {"time", "z"}, or ("obs",)
        Dimensions to combine them along (`OutputSpec.concat_along`):

        - ``()``: no combination, a single dataset is expected;
        - ``("time",)``: see `concat_time`;
        - ``("obs",)``: concatenation along "obs", sorted by time (eddy
          detections);
        - ``("z",)`` or ``("time", "z")``: see `concat_time_z`.
    keep_unmerged: bool
        Without `along`, return the datasets as a list when there are
        several, instead of raising an error (`OutputSpec.keep_unmerged`).

    Returns
    -------
    xarray.Dataset or list of xarray.Dataset

    Raises
    ------
    ArmoorError
        If several datasets cannot be combined, or `along` is not supported.
    """
    along = tuple(along or ())
    if not along:
        if len(datasets) == 1:
            return datasets[0]
        if keep_unmerged:
            return list(datasets)
        logger.info("Concatenation request: %s datasets: %s", len(datasets), datasets)
        raise ArmoorError("Multi-dataset concatenation not implemented")
    if along == ("time",):
        return concat_time(datasets)
    if along == ("obs",):
        return xr.concat(datasets, "obs").sortby("time")
    if set(along) <= {"time", "z"}:
        return concat_time_z(datasets, along)
    raise ArmoorError(f"Cannot combine datasets along {along}")


def _split_time_steps(datasets):
    """Split the datasets that have several time steps into one per time step"""
    if not any(ds.sizes.get("time", 1) > 1 for ds in datasets):
        return list(datasets)
    out = []
    for ds in datasets:
        if ds.sizes.get("time", 1) > 1:
            out.extend(ds.isel(time=[itime]) for itime in range(ds.sizes["time"]))
        else:
            out.append(ds)
    return out


def _recompute_trange_attr(ds, datasets):
    """Set the "trange" attr to the time span of datasets merged from several ranges

    `xr.concat` keeps the attrs of the first input, so a "trange" tag (set
    per trange_seq bucket by `ranges.trange_seq`) would otherwise still show
    only the first bucket's bounds once several buckets are merged into one
    output. It is kept when all the inputs come from the same bucket.
    """
    tranges = {d.attrs.get("trange") for d in datasets}
    if "trange" in ds.attrs and len(tranges) > 1 and "time" in ds.dims:
        t1 = pd.Timestamp(ds.time.min().values)
        t2 = pd.Timestamp(ds.time.max().values)
        ds.attrs["trange"] = f"[{t1:%Y-%m-%dT%H:%M:%S}_{t2:%Y-%m-%dT%H:%M:%S}["
    return ds


def concat_time(datasets):
    """Concatenate datasets along time

    The datasets with several time steps are first split into one per time
    step. Whole-window averages (see `armoor.ranges.tag_period`) have no
    "time" axis: they are combined along their own `PERIOD_DIM` and merged in
    next to the time-dependent variables. The variables of different
    dimensions are concatenated separately (see `concat_then_merge`).

    The "vrange" attrs of the inputs are gathered in a list, without
    duplicates, and "trange" spans all the time steps when the inputs come
    from several time ranges.

    Parameters
    ----------
    datasets: list of xarray.Dataset

    Returns
    -------
    xarray.Dataset
    """
    period_datasets = [ds for ds in datasets if PERIOD_DIM in ds.sizes and "time" not in ds.sizes]
    datasets = [ds for ds in datasets if not any(ds is pds for pds in period_datasets)]
    if period_datasets:
        period_concat = concat_then_merge(period_datasets, dim=PERIOD_DIM)
        if not datasets:
            return period_concat
        return xr.merge([concat_time(datasets), period_concat], combine_attrs="override")

    datasets = _split_time_steps(datasets)
    concatenated = concat_then_merge(datasets)
    concatenated = _recompute_trange_attr(concatenated, datasets)

    # Compare by equality (not a set/dict) since vrange_value may itself be
    # an unhashable list: concatenating many single-time slices of the same
    # vrange bin would otherwise repeat the same value once per slice.
    vrange_attrs = [ds.range.vrange_value for ds in datasets if ds.range.vrange_value]
    if vrange_attrs:
        deduped = []
        for v in vrange_attrs:
            if v not in deduped:
                deduped.append(v)
        concatenated.attrs["vrange"] = deduped

    return concatenated


def concat_time_z(datasets, along):
    """Merge datasets split along "time" and/or "z" back into one

    Each input is one time-group and/or one vertical group produced upstream
    by the range processing (``ranges.tfreq``/``trange_seq`` and
    ``ranges.vlevels``); this reassembles them along `along` so that an otype
    like ``mdiagts`` can render a single figure over the full dataset.

    Parameters
    ----------
    datasets: list of xarray.Dataset
        One per upstream time and/or vertical group.
    along: sequence of {"time", "z"}

    Returns
    -------
    xarray.Dataset
    """
    dss = list(datasets)
    if "time" in along:
        dss = _split_time_steps(dss)

    if "z" in along:
        if "time" in along:
            groups = {}
            for ds in dss:
                groups.setdefault(pd.Timestamp(ds.time.values[0]), []).append(ds)
            dss = [merge_z_group(g) for g in groups.values()]
        else:
            dss = [merge_z_group(dss)]

    if "time" in along:
        dss = sorted(dss, key=lambda d: pd.Timestamp(d.time.values[0]))
        return concat_time(dss)
    return dss[0]


def merge_z_group(group):
    """Merge the vertical fragments of one time step back into one dataset

    Native/explicit vlevel fragments (tagged via ``attrs["vlevel"]``) each
    cover a distinct depth: concatenating them along "z" reconstructs the full
    profile. vrange bins (tagged via ``attrs["vrange"]``) instead each keep
    the *same* full native depth range, just NaN-masked outside their own bin:
    they are combined with `combine_first` (first non-null value wins).

    Parameters
    ----------
    group: list of xarray.Dataset
        Datasets covering the same time step, one per vertical fragment.

    Returns
    -------
    xarray.Dataset
    """
    if len(group) == 1:
        return group[0]
    if "depth" in group[0].variables:
        depths = [tuple(np.round(np.asarray(g["depth"]).ravel(), 6)) for g in group]
        if len(set(depths)) == 1:
            merged = group[0]
            for g in group[1:]:
                merged = merged.combine_first(g)
            merged.attrs = group[0].attrs
            return merged

    ds = xr.concat(sorted(group, key=lambda d: float(d.attrs.get("vlevel", 0))), dim="z")
    # "vlevel" would otherwise still name the first fragment's level, while
    # the dataset now spans all of them.
    ds.attrs.pop("vlevel", None)
    return ds


def concat_then_merge(datasets, dim="time"):
    """
    Merge and concatenate a list of heterogeneous xarray datasets.

    This function is designed for datasets that may contain variables
    with different dimension structures (e.g., (time, z, member) and
    (time, member)). It ensures a safe combination by:

    1. Grouping datasets by the dimensional structure of their variables
    2. Concatenating datasets within each homogeneous group along a given dimension
    3. Merging the resulting grouped datasets into a single Dataset

    Parameters
    ----------
    datasets : list of xr.Dataset
        List of xarray datasets to be combined. Each dataset may contain
        variables with different dimensionalities.
    dim : str, optional
        Dimension along which to concatenate datasets (default is "time").

    Returns
    -------
    xr.Dataset
        A single merged dataset containing all variables concatenated
        along the specified dimension where applicable.

    Notes
    -----
    - Variables sharing the same dimensional structure are concatenated
      together.
    - Variables with different dimensions are handled in separate groups
      and merged afterward. Groups whose length along `dim` doesn't match
      the dominant group (e.g. mld vs. vertical-range-split ptemp/sal) get
      their dim/coord names suffixed with `GROUP_SUFFIX` so they still
      merge in without a bogus label alignment or being dropped.
    - This is particularly useful for oceanographic or atmospheric datasets
      with mixed 2D/3D variables.

    """

    groups = defaultdict(list)

    for ds in datasets:
        signature = tuple(sorted(frozenset(ds[var].dims) for var in ds.data_vars))
        groups[signature].append(ds)

    concat_groups = [xr.concat(dss, dim=dim, combine_attrs="override") for dss in groups.values()]

    if len(concat_groups) > 1:
        # Variables with a dims signature that doesn't include the vertical
        # ranging axis (e.g. mld, which has no "z" dim) only get one
        # sub-dataset per real time step, while variables split per
        # vertical-range bin (e.g. ptemp, sal) get one per bin -- all
        # sharing the same timestamp. Their concatenated groups then have
        # mismatched lengths along `dim` with duplicate coordinate values,
        # which xr.merge cannot align by label. Rather than dropping the
        # minor group(s) (which would silently lose e.g. mld from every
        # plot/output built on this otype), give them private dim/coord
        # names so every variable survives the merge; diagdisp() and
        # friends only care about raw values, not dim/coord names.
        max_len = max(cg.sizes[dim] for cg in concat_groups)
        dominant = [cg for cg in concat_groups if cg.sizes[dim] == max_len]
        minor = [cg for cg in concat_groups if cg.sizes[dim] != max_len]
        shared_names = set().union(*(set(cg.dims) | set(cg.variables) for cg in dominant))
        renamed_minor = []
        for i, cg in enumerate(minor):
            overlap = shared_names & (set(cg.dims) | set(cg.variables))
            if overlap:
                logger.debug(
                    "concat_then_merge: renaming %s on group %s "
                    "(vars=%s) to avoid a '%s' cardinality mismatch",
                    sorted(overlap),
                    i,
                    list(cg.data_vars),
                    dim,
                )
                cg = cg.rename({name: f"{name}{GROUP_SUFFIX}{i}" for name in overlap})
            renamed_minor.append(cg)
        concat_groups = dominant + renamed_minor

    return xr.merge(concat_groups, combine_attrs="override")
