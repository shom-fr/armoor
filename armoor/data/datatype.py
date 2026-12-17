"""Data source type hierarchy for armoor-data.

Different kinds of input (ocean-model output vs. output from ocean analysis
tools such as eddy-detection trackers) need different variables, different
metazone-parameter compatibility rules, and eventually different output/plot
behavior. This mirrors ``armoor.comp.comparison``'s ``Comparison`` hierarchy,
which solves the same shape of problem for ``armoor-comp-*``.
"""

from armoor import ArmoorError
from armoor.chunks import MAP
from armoor.output_spec import OutputSpec, check_outputs_params

_REGISTRY = {}  # fmt string -> DataType instance
_BY_NAME = {}  # DataType.name -> DataType instance


class DataType:
    """One kind of armoor-data input.

    Subclasses register themselves under every fmt string listed in
    ``fmts`` (many fmt values can map to the same type), and under their
    own ``name`` (used to recover the type later from ``ds.attrs["data_type"]``,
    since `fmt` itself doesn't survive past the initial load -- see
    armoor.data.load).
    """

    name = None
    fmts = ()
    data_vars = []
    forbidden_params = []
    outputs_params = {}
    plotter_cls = None
    is_climatology = False
    chunk_type = None  # armoor.chunks.ChunkType of the load outputs
    #: Weight the samples of mean/std by the size of their grid cell (see
    #: `armoor.comp.comparison.Comparison.stats_weighted`): model outputs only.
    stats_weighted = False

    def __init_subclass__(cls, **kwargs):
        """Register `cls` in the module-level registries.

        Parameters
        ----------
        cls : type
            The subclass being created.
        **kwargs
            Forwarded to `super().__init_subclass__`.

        Returns
        -------
        None
        """
        super().__init_subclass__(**kwargs)
        check_outputs_params(cls)
        if cls.name is not None:
            instance = cls()
            _BY_NAME[cls.name] = instance
            for fmt in cls.fmts:
                _REGISTRY[fmt] = instance

    def compute_diags(self, ds, otype):
        """Add the diagnostics of this data type to a dataset of an output

        No-op by default.

        Parameters
        ----------
        ds : xarray.Dataset
            Dataset of an output, once combined.
        otype : str
            Output type (``otype``), like ``"pdf_eddies"``.

        Returns
        -------
        xarray.Dataset
            `ds`, with the diagnostics added.
        """
        return ds

    def validate_load_params(self, fmt, metazones):
        """Check that metazone configs are compatible with this data type.

        No-op when the type has no `forbidden_params`.

        Parameters
        ----------
        fmt : str
            The data.ini `fmt` value being loaded, used only in the error
            message.
        metazones : dict
            Mapping of metazone name to its parameters.

        Returns
        -------
        None

        Raises
        ------
        ArmoorError
            If any metazone configures one of `forbidden_params`.
        """
        if not self.forbidden_params:
            return
        for mz_name, mparams in metazones.items():
            if any(p in mparams for p in self.forbidden_params):
                raise ArmoorError(
                    f"Outputs from {self.name} cannot use {self.forbidden_params}. "
                    f"Metazone '{mz_name}' configures one of them even though "
                    f"fmt={fmt!r}."
                )


class DataOceanModel(DataType):
    """Ocean-model gridded output (hycom, croco, cmems_model, ...)."""

    name = "ocean_model"
    fmts = ("hycom", "croco", "croco_xios", "cmems_model")
    stats_weighted = True
    outputs_params = {
        "maps": OutputSpec(split_by=("time", "z"), stats_over=("time", "z")),
        "timeseries": OutputSpec(
            split_by=("z",),
            concat_along=("time",),
            stats_over=("time", "z", "y", "x"),
        ),
        "vprofiles_sel": OutputSpec(
            # Vertical profiles, one figure per trange/time and/or
            # vrange/vlevel group -- works with or without cloud
            # (_mvprofiles overlays every point/member as its own line).
            # Needs an actual grouping param configured: a bare metazone
            # (no tfreq/trange_seq/vlevel/vrange at all) only has the
            # native-z fallback to split by, which isn't a real
            # "selection" -- use mvprofiles there instead.
            split_by=("time", "z"),
            requires={"selection": ("tfreq", "trange_seq", "vlevel", "vrange")},
            conflicts={"vertical": ("vlevel",)},
        ),
        "mvprofiles": OutputSpec(
            # Vertical profiles, every point/member overlaid on one figure
            # per variable, merged across the whole series -- works with
            # or without cloud. concat over both time and z (not just
            # time) so the native-z-fallback case (no vlevel/vrange
            # configured, one file per native level) gets reassembled
            # into one full profile instead of 384 single-level slices;
            # _merge_z_group keeps vrange bins from being wrongly
            # duplicated along z.
            concat_along=("time", "z"),
            conflicts={"vertical": ("vlevel",)},
        ),
        "uvprofiles": OutputSpec(
            # Cloud vertical profiles, one figure per point in the cloud.
            # concat (not split) over both time and z -- see mvprofiles.
            concat_along=("time", "z"),
            requires={"horizontal": ("cloud",)},
            conflicts={"vertical": ("vlevel",)},
        ),
        "diagts_sel": OutputSpec(
            # Theta-saln diagram, one figure per trange/time and/or
            # vrange/vlevel group -- works with or without cloud
            # (_mdiagts stacks every point into "npt" regardless). Needs
            # an actual grouping param configured -- see vprofiles_sel.
            split_by=("time", "z"),
            requires={"selection": ("tfreq", "trange_seq", "vlevel", "vrange")},
        ),
        "mdiagts": OutputSpec(
            # Theta-saln diagram merging every time/z group into one
            # dataset (no sort -> single group; concat over both dims) so
            # mdiagts() -- which stacks everything into a single "npt"
            # dim -- draws one figure over the whole dataset, with no
            # splitting and no time/z loop in the plot function itself.
            # Works with or without cloud. vrange is allowed (like
            # mvprofiles): _merge_z_group recombines the NaN-masked bins
            # with combine_first, so the figure covers the selected depths.
            concat_along=("time", "z"),
            conflicts={"vertical": ("vlevel",)},
        ),
        "udiagts": OutputSpec(
            # Cloud theta-saln diagram, one figure per profile in the cloud.
            concat_along=("time", "z"),
            requires={"horizontal": ("cloud",)},
            conflicts={"vertical": ("vlevel",)},
        ),
        "vsections": OutputSpec(
            concat_along=("time", "z"),
            requires={"horizontal": ("section",)},
            conflicts={"vertical": ("vlevel",)},
        ),
        "mapseries": OutputSpec(
            # One zarr per (time-bin, z) -- same split_by as "maps", deliberately
            # *not* concat_along=("time",): one output file per plot keeps
            # main_plot's one-task-per-zarr parallelism, instead of forcing an
            # entire series' worth of frames through a single worker. No
            # stats_over -> every timestep gets its own frame, never aggregated. The
            # color scale is still fixed once over the whole series -- see
            # OutputProcessor._resolve_series_ranges, which pools it via a
            # pre-pass and attaches it as attrs, since a single zarr here no
            # longer holds the full series to compute it from directly.
            split_by=("time", "z"),
        ),
        "wavenumber_spectrum": OutputSpec(
            # Isotropic wavenumber spectra of the maps, averaged over each
            # time interval (trange_seq, or the whole tbound) or of each
            # time step (tfreq), and over the levels of a vertical interval
            # (see armoor.spectra.Spectra): one zarr per time and vertical
            # group, combined along time. Needs a grid, not points nor a
            # section.
            split_by=("time", "z"),
            concat_along=("time",),
            spectra="wavenumber",
            conflicts={"horizontal": ("cloud", "section")},
        ),
        "frequency_spectrum": OutputSpec(
            # Frequency spectra of the time series at each point or grid
            # cell, averaged over them and over the levels of a vertical
            # interval (see armoor.spectra.Spectra): one zarr per time
            # interval (trange_seq, or the whole tbound) and vertical
            # group, combined along time. A time step (tfreq) has none.
            split_by=("time", "z"),
            concat_along=("time",),
            spectra="frequency",
            conflicts={"time": ("tfreq",)},
        ),
    }


class DataWoa18(DataOceanModel):
    """WOA18 climatology (ocean-model-shaped output, but a climatology)."""

    name = "woa18"
    fmts = ("woa18",)
    is_climatology = True
    stats_weighted = False  # gridded observations


class DataBobyclim(DataOceanModel):
    """Bobyclim climatology (ocean-model-shaped output, but a climatology)."""

    name = "bobyclim"
    fmts = ("bobyclim",)
    is_climatology = True
    stats_weighted = False  # gridded observations


class DataSstSatellite(DataOceanModel):
    """Satellite SST products (cmems_sst_l4, cmems_sst_l3, cersat_sst_l3) --
    ocean-model-shaped output (ptemp only, see
    armoor.data.open_decode.open_decode_sst_satellite), same
    outputs_params/plotter_cls as DataOceanModel. Surface-only (no depth/z
    at all, unlike model output, which can have several vertical levels) --
    vlevel/vrange configured on a metazone shared with a depth-resolved
    source are silently ignored for this one rather than rejected (see
    OutputProcessor._apply_interpolations/_apply_range_processing's "z"
    dimension guards)."""

    name = "sst_satellite"
    fmts = ("cmems_sst_l4", "cmems_sst_l3", "cersat_sst_l3")
    stats_weighted = False  # gridded observations
    chunk_type = MAP


class DataMeteo(DataOceanModel):
    """Atmospheric forcing (Arpège instantaneous GRIB2 -- wind u10/v10,
    2m fields, ...), ocean-model-shaped output (see
    armoor.data.open_decode.open_decode_arpege_insta and cf_meteofrance.cfg,
    which maps u10/v10 to the canonical "u"/"v" names) -- but restricted to
    the otypes that make sense for a surface-only, non-oceanographic
    source: "timeseries" and the map family ("maps", "mapseries").
    mapseries's vector rendering (quiver/barbs) is variable-name-driven,
    so wind gets it for free exactly like ocean current does. The
    vertical-profile/theta-saln otypes (vprofiles_sel, mvprofiles,
    uvprofiles, diagts_sel, mdiagts, udiagts) are meaningless here (no
    ptemp/sal) and are deliberately absent, not just discouraged --
    _validate_output_compatibility already treats any otype missing from
    outputs_params as unsupported.

    Like DataSstSatellite, vlevel/vfreq/vrange configured on a metazone
    shared with a depth-resolved sibling (e.g. the ocean model this data
    forces) are silently ignored for this source rather than rejected --
    same "z" dimension guards in OutputProcessor._apply_interpolations/
    _apply_range_processing."""

    name = "meteo"
    fmts = ("arpege_insta",)
    outputs_params = {
        otype: params
        for otype, params in DataOceanModel.outputs_params.items()
        if otype in ("timeseries", "maps", "mapseries")
    }


class DataEddies(DataType):
    """Eddy-detection tool output (py-eddy-tracker, sacso, shoot)."""

    name = "eddies"
    fmts = ("eddy_pet", "eddy_sacso", "eddy_shoot")
    data_vars = ["vmax_area", "vmax_radius"]
    forbidden_params = ["tfreq", "vlevel", "vrange", "cloud"]
    outputs_params = {
        "pdf_eddies": OutputSpec(
            # Eddy detections are obs-indexed (one row per detection), not
            # on a regular time/z grid -- concatenate along "obs" instead
            # of the time/z-based stats_over/split_by the other types of
            # armoor.data.datatype use. See armoor.diags.eddies.pdf.
            concat_along=("obs",),
        ),
    }

    def compute_diags(self, ds, otype):
        """Add the radius of the detections, and their pdfs for ``pdf_eddies``

        Parameters
        ----------
        ds : xarray.Dataset
            Eddy detections of an output, once combined.
        otype : str
            Output type (``otype``).

        Returns
        -------
        xarray.Dataset
            `ds`, with `vmax_radius` added (see
            `armoor.diags.eddies.compute_vars`), or its pdfs for
            ``pdf_eddies`` (see `armoor.diags.eddies.pdf`).
        """
        from armoor.diags.eddies import compute_vars, pdf

        ds = compute_vars(ds)
        if otype == "pdf_eddies":
            ds = pdf(ds)
        return ds


def get_data_type(fmt: str) -> DataType:
    """Look up the DataType for a data.ini `fmt` value.

    Any fmt not explicitly registered is treated as ocean_model, matching
    today's implicit, universal behavior.

    Parameters
    ----------
    fmt : str
        The data.ini `fmt` value (e.g. ``"hycom"``, ``"eddy_pet"``).

    Returns
    -------
    DataType
        The registered instance for `fmt`, or the `DataOceanModel`
        instance if `fmt` is not registered.
    """
    return _REGISTRY.get(fmt, _REGISTRY["hycom"])


def get_data_type_by_name(name) -> DataType:
    """Look up the DataType by its canonical name (e.g. ds.attrs["data_type"]).

    Falls back to ocean_model for None/unrecognized names -- covers older
    outputs written before this attr existed.

    Parameters
    ----------
    name : str or None
        Canonical `DataType.name` (e.g. ``"ocean_model"``, ``"eddies"``).

    Returns
    -------
    DataType
        The registered instance for `name`, or the `DataOceanModel`
        instance if `name` is None/unrecognized.
    """
    return _BY_NAME.get(name, _BY_NAME["ocean_model"])
