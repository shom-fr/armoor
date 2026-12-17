"""Declaration of how an output type groups, combines and reduces its files

Each :class:`armoor.comp.comparison.Comparison` and
:class:`armoor.data.datatype.DataType` maps the output types (``otype``) it
supports to an :class:`OutputSpec` in its ``outputs_params`` class attribute.
"""

from collections.abc import Mapping
from dataclasses import dataclass, fields

#: Dimensions the input files can be split by, from their range suffix
SPLIT_DIMS = ("time", "z")

#: Dimensions the files of a group can be concatenated along
CONCAT_DIMS = ("time", "z", "obs")

#: Dimensions of the spectra (see armoor.spectra)
SPECTRAL_DIMS = ("wavenumber", "frequency")


def _as_tuple(value, name):
    """Turn a string, a list or a tuple of strings into a tuple"""
    if value is None:
        return ()
    if isinstance(value, str):
        return (value,)
    value = tuple(value)
    if not all(isinstance(item, str) for item in value):
        raise TypeError(f"{name} must hold strings: {value!r}")
    return value


def _as_param_groups(value, name):
    """Turn a ``{category: [param, ...]}`` mapping into sorted, hashable pairs"""
    if not value:
        return ()
    if isinstance(value, Mapping):
        value = value.items()
    return tuple(sorted((category, _as_tuple(params, name)) for category, params in value))


@dataclass(frozen=True)
class OutputSpec:
    """How an output type groups, combines and reduces its input files

    Parameters
    ----------
    split_by: tuple of {"time", "z"}
        Split the input files into groups by their time and/or vertical
        range suffix: one output store per group.
    concat_along: tuple of {"time", "z"}, or ("obs",)
        Combine the files of a group along these dimensions. Without it, a
        group holds a single file, unless `keep_unmerged` is set.
    stats_over: tuple of str
        Dimensions to compute the statistics over. None are computed when
        empty.
    include_period: bool
        Also read the whole-window averages (see
        :func:`armoor.ranges.tag_period`), which are skipped otherwise.
    requires: mapping of str to tuple of str
        For each category, at least one of the metazone parameters that the
        output needs, like ``{"time": ("trange_seq",)}``.
    conflicts: mapping of str to tuple of str
        For each category, the metazone parameters that the output cannot be
        used with, like ``{"vertical": ("vlevel",)}``.
    per_profile: bool
        Comparisons: one entry per reference profile, each with the product
        member closest to it (``uvprofiles``, ``udiagts``).
    keep_unmerged: bool
        Comparisons: a group may hold several datasets that are not combined,
        like files of different dimensions; they are saved as numbered
        children of their node instead of raising an error.
    member_mean_only: bool
        Comparisons: the plots of the output only use the member-averaged
        product, so the member-resolved data are not kept.
    spectra: {"wavenumber", "frequency"}, None
        Compute the spectra along this dimension of the data combined over
        the files of a group (see :func:`armoor.spectra.get_spectra`),
        instead of the statistics of each file. Comparisons compare those of
        the product and of the reference (see :mod:`armoor.comp.spectra`).
        Split by time, for one spectrum per time interval.

    Raises
    ------
    TypeError
        If a parameter is unknown or of the wrong type.
    ValueError
        If a dimension is not supported.
    """

    split_by: tuple[str, ...] = ()
    concat_along: tuple[str, ...] = ()
    stats_over: tuple[str, ...] = ()
    include_period: bool = False
    requires: tuple[tuple[str, tuple[str, ...]], ...] = ()
    conflicts: tuple[tuple[str, tuple[str, ...]], ...] = ()
    per_profile: bool = False
    keep_unmerged: bool = False
    member_mean_only: bool = False
    spectra: str | None = None

    def __post_init__(self):
        set_ = object.__setattr__  # frozen
        for name in ("split_by", "concat_along", "stats_over"):
            set_(self, name, _as_tuple(getattr(self, name), name))
        for name in ("requires", "conflicts"):
            set_(self, name, _as_param_groups(getattr(self, name), name))
        for field in fields(self):
            if field.type is bool and not isinstance(getattr(self, field.name), bool):
                raise TypeError(f"{field.name} must be a bool: {getattr(self, field.name)!r}")
        if unknown := set(self.split_by) - set(SPLIT_DIMS):
            raise ValueError(f"Cannot split by {sorted(unknown)}: only by {SPLIT_DIMS}")
        if unknown := set(self.concat_along) - set(CONCAT_DIMS):
            raise ValueError(
                f"Cannot concatenate along {sorted(unknown)}: only along {CONCAT_DIMS}"
            )
        if "obs" in self.concat_along and len(self.concat_along) > 1:
            raise ValueError("Cannot concatenate along obs and another dimension")
        if self.spectra is not None and self.spectra not in SPECTRAL_DIMS:
            raise ValueError(f"No spectra along {self.spectra!r}: only along {SPECTRAL_DIMS}")
        if self.spectra and (self.stats_over or self.per_profile or self.keep_unmerged):
            raise ValueError("Spectra exclude stats_over, per_profile and keep_unmerged")

    def check_mparams(self, mparams) -> str | None:
        """Check that the parameters of a metazone suit this output

        Parameters
        ----------
        mparams: dict
            Metazone parameters

        Returns
        -------
        str or None
            Why the output cannot be made for this metazone, or None if it can.
        """
        for category, params in self.requires:
            if not set(params) & set(mparams):
                return f"missing {category} parameter, one of {list(params)}"
        for category, params in self.conflicts:
            if conflicting := sorted(set(params) & set(mparams)):
                return f"conflicting {category} parameter {conflicting}"
        return None

    def data_key(self):
        """Key equal for the specs whose outputs hold the same data

        The metazone constraints (`requires` and `conflicts`) say for which
        metazones an output is made, not what it holds.
        """
        return tuple(
            getattr(self, field.name)
            for field in fields(self)
            if field.name not in ("requires", "conflicts")
        )


def check_outputs_params(cls):
    """Check that each value of the ``outputs_params`` of a class is an `OutputSpec`

    Parameters
    ----------
    cls: type
        A :class:`~armoor.comp.comparison.Comparison` or
        :class:`~armoor.data.datatype.DataType` subclass.

    Raises
    ------
    TypeError
        If an otype is not mapped to an `OutputSpec`, like a dictionary of the
        former format.
    """
    for otype, spec in cls.outputs_params.items():
        if not isinstance(spec, OutputSpec):
            raise TypeError(
                f"{cls.__name__}.outputs_params[{otype!r}] must be an "
                f"armoor.output_spec.OutputSpec, not {type(spec).__name__}: {spec!r}"
            )
