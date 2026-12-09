"""Input/Output utility functions for command-line argument parsing and data saving.

This module provides utility functions for adding standardized command-line arguments
related to input/output operations and saving xarray datasets in various formats.

Heavy imports (dask, armoor.io) are deferred to the functions that need them
so that importing this module for argument-parser setup is fast.
"""

import logging
from argparse import ArgumentParser, Namespace
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator, Optional

import xarray as xr

from armoor import ArmoorError
from armoor.misc import comma_separated, str2bool
from armoor.cli.log import main_setup_logging

logger = logging.getLogger(__name__)


#: Stages of the armoor-comp-* pipelines, in their order of execution.
COMP_STAGES = ("load", "coloc", "output", "plot")
#: Stages of the armoor-data pipeline: no colocation.
DATA_STAGES = ("load", "output", "plot")
#: Shortcuts accepted by --only and --skip.
STAGE_ALIASES = {"comp": ("coloc", "output")}

#: Default number of dask threads and plotting processes.
DEFAULT_NWORKERS = 4

# Options replaced by --only/--skip/--from-*/--datasets/--otypes/--nworkers.
# Still accepted, hidden from the help, with a deprecation warning.
_DEPRECATED_DASK_IGNORED = (
    "dask_processes",
    "dask_memorylimit",
    "dask_dashboardaddress",
    "dask_localdirectory",
)


def add_comp_parser_arguments(
    parser: ArgumentParser,
    default_level: str = "info",
    has_coloc: bool = True,
    default_jsonfile: str = 'ncs_{func_comp}.json',
) -> None:
    """Add the arguments shared by armoor-data and every ``armoor-comp-*`` CLI.

    The pipeline runs the stages ``load``, ``coloc`` (comparisons only),
    ``output`` and ``plot``, in this order. ``--only`` or ``--skip`` select
    consecutive stages; the first selected stage after ``load`` reads what
    the previous one wrote, given with ``--from-load``, ``--from-coloc`` or
    ``--from-output``. See `get_stage_request`.

    Parameters
    ----------
    parser : argparse.ArgumentParser
    default_level : str
        Default ``--log-level``.
    has_coloc : bool
        Whether the pipeline has a colocation stage (False for armoor-data).
    default_jsonfile : str
        Default ``--jsonfile`` path template (``{func_comp}`` is filled in
        by the caller).
    """
    from argparse import SUPPRESS

    stages = COMP_STAGES if has_coloc else DATA_STAGES
    stage_names = ", ".join(stages + (tuple(STAGE_ALIASES) if has_coloc else ()))
    parser.set_defaults(_stages=stages)

    parser.add_argument('metazones', type=comma_separated, help="List of metazone to be processed.")
    parser.add_argument('cfgfile', type=Path, help="Path of the configuration file.")
    parser.add_argument(
        '-m',
        '--metazonesfile',
        type=Path,
        help="Path of the configuration file dedicated to the description of metazones.",
        default="metazones.cfg",
    )
    add_tbound_parser_arguments(parser)
    parser.add_argument(
        '--jsonfile',
        type=Path,
        default=default_jsonfile,
        help="Path of the output json file. When the run stops before the plot stage, "
        "it is the input of the next stage (see --from-*).",
    )

    group = parser.add_argument_group("stages")
    exclusive = group.add_mutually_exclusive_group()
    exclusive.add_argument(
        '--only',
        type=comma_separated,
        default=None,
        metavar='STAGE,...',
        help=f"Run only these consecutive stages, among: {stage_names}"
        + (" (comp = coloc,output)." if has_coloc else "."),
    )
    exclusive.add_argument(
        '--skip',
        type=comma_separated,
        default=None,
        metavar='STAGE,...',
        help="Run all the stages but these ones. The remaining ones must be consecutive.",
    )
    group.add_argument(
        '--from-load',
        type=comma_separated,
        default=None,
        metavar='JSON,...',
        help="JSON files written by the load stage, for a run that skips it. "
        "When the load stage runs, the datasets of the files named load_<dataset>.json "
        "(written by the HPC load jobs) are not loaded again.",
    )
    if has_coloc:
        group.add_argument(
            '--from-coloc',
            type=Path,
            default=None,
            metavar='JSON',
            help="JSON file written by the coloc stage, for a run that starts at output.",
        )
    group.add_argument(
        '--from-output',
        type=Path,
        default=None,
        metavar='JSON',
        help="JSON file written by the output stage, for a run that only plots.",
    )
    group.add_argument(
        '--datasets',
        type=comma_separated,
        default=None,
        metavar='KEY,...',
        help="Load only these datasets of the [data] section.",
    )
    group.add_argument(
        '--otypes',
        type=comma_separated,
        default=None,
        metavar='OTYPE,...',
        help="Compute and plot only these output types of the [outputs] section.",
    )

    parser.add_argument(
        '-j',
        '--nworkers',
        type=int,
        default=None,
        metavar='N',
        help=f"Number of threads of dask and of plotting processes (default: {DEFAULT_NWORKERS}).",
    )
    parser.add_argument(
        '--hosts-cfg',
        type=Path,
        default=None,
        metavar='PATH',
        help="Path to a woom hosts.cfg file for HPC scheduler detection. "
        "If absent, armoor runs in background mode.",
    )

    # Deprecated options, hidden from the help: see get_stage_request
    parser.add_argument('--filters-only', action='store_true', help=SUPPRESS)
    if has_coloc:
        parser.add_argument('--coloc-only', action='store_true', help=SUPPRESS)
    parser.add_argument('--no-plot', action='store_true', help=SUPPRESS)
    parser.add_argument('--plot-only', default=None, help=SUPPRESS)
    parser.add_argument('--input-json', type=Path, default=None, help=SUPPRESS)
    parser.add_argument('--load-only', default=None, help=SUPPRESS)
    parser.add_argument('--input-zarrs', type=comma_separated, default=None, help=SUPPRESS)
    parser.add_argument('--dask-nworkers', type=int, default=None, help=SUPPRESS)
    for name in _DEPRECATED_DASK_IGNORED:
        parser.add_argument('--' + name.replace('_', '-'), default=None, help=SUPPRESS)


@dataclass(frozen=True)
class StageRequest:
    """Stages of a pipeline run and their inputs, see `get_stage_request`.

    Attributes
    ----------
    stages : tuple of str
        Consecutive stages to run, in their order.
    from_load : list of str or None
        Load JSON files ``{metazone: [zarr]}``.
    from_coloc : Path or None
        Coloc JSON file ``{metazone: {ref: {prod: [zarr]}}}``.
    from_output : Path or None
        Output JSON file ``{otype: {metazone: [zarr]}}``.
    datasets : list of str or None
        Dataset keys to load, all of them if None.
    otypes : list of str or None
        Output types to compute and plot, all of them if None.
    nworkers : int
        Number of dask threads and plotting processes.
    """

    stages: tuple
    from_load: list | None = None
    from_coloc: Path | None = None
    from_output: Path | None = None
    datasets: list | None = None
    otypes: list | None = None
    nworkers: int = DEFAULT_NWORKERS

    @property
    def first(self):
        """First stage to run."""
        return self.stages[0]

    @property
    def last(self):
        """Last stage to run."""
        return self.stages[-1]

    @property
    def kw_dask(self):
        """Dask arguments in the form of `get_dask_args`."""
        return (self.nworkers, False, None, None, None)


def _expand_stages(names, all_stages, option):
    """Return the set of stages named in `names`, with the aliases expanded."""
    stages = set()
    for name in names:
        if name in STAGE_ALIASES and set(STAGE_ALIASES[name]) <= set(all_stages):
            stages.update(STAGE_ALIASES[name])
        elif name in all_stages:
            stages.add(name)
        else:
            raise ArmoorError(
                f"{option}: unknown stage {name!r}, expected one of {', '.join(all_stages)}"
            )
    return stages


def _deprecated(old, new):
    logger.warning(f"{old} is deprecated, use {new} instead.")


def get_stage_request(args: Namespace) -> StageRequest:
    """Build the stages of a run from the parsed arguments.

    The deprecated options are translated, with a warning:

    ===================== =====================================
    Deprecated            Replacement
    ===================== =====================================
    --filters-only        --only load
    --coloc-only          --only load,coloc
    --no-plot             --skip plot
    --plot-only OTYPE     --only plot --otypes OTYPE
    --input-json JSON     --from-output JSON
    --load-only KEY       --only load --datasets KEY
    --input-zarrs JSON,.. --from-load JSON,.. (and no load stage)
    --dask-nworkers N     --nworkers N
    ===================== =====================================

    The other ``--dask-*`` options are ignored.

    Parameters
    ----------
    args : argparse.Namespace
        Arguments parsed by a parser set up with `add_comp_parser_arguments`.

    Returns
    -------
    StageRequest

    Raises
    ------
    ArmoorError
        If the selected stages are not consecutive, if the input of the
        first stage is missing, or if an option does not apply to them.
    """
    all_stages = args._stages
    only, skip = args.only, args.skip
    from_load, from_output = args.from_load, args.from_output
    from_coloc = getattr(args, "from_coloc", None)
    datasets, otypes, nworkers = args.datasets, args.otypes, args.nworkers

    # Deprecated options
    legacy_only = None
    if args.filters_only:
        _deprecated("--filters-only", "--only load")
        legacy_only = ["load"]
    if getattr(args, "coloc_only", False):
        _deprecated("--coloc-only", "--only load,coloc")
        legacy_only = ["load", "coloc"]
    if args.load_only is not None:
        _deprecated("--load-only", "--only load --datasets")
        legacy_only, datasets = ["load"], [args.load_only]
    if args.plot_only is not None:
        _deprecated("--plot-only", "--only plot --otypes")
        legacy_only, otypes = ["plot"], [args.plot_only]
    if args.no_plot:
        _deprecated("--no-plot", "--skip plot")
        if skip is None and only is None and legacy_only is None:
            skip = ["plot"]
    if legacy_only is not None:
        if only is not None or skip is not None:
            raise ArmoorError("Deprecated stage options cannot be combined with --only or --skip.")
        only = legacy_only
    if args.input_json is not None:
        _deprecated("--input-json", "--from-output")
        from_output = from_output or args.input_json
    if args.input_zarrs is not None:
        _deprecated("--input-zarrs", "--from-load")
        from_load = from_load or args.input_zarrs
    if args.dask_nworkers is not None:
        _deprecated("--dask-nworkers", "--nworkers")
        nworkers = nworkers or args.dask_nworkers
    for name in _DEPRECATED_DASK_IGNORED:
        if getattr(args, name, None) is not None:
            logger.warning(f"--{name.replace('_', '-')} is deprecated and ignored.")

    # Stages: consecutive ones only
    if only is not None:
        selected = _expand_stages(only, all_stages, "--only")
    elif skip is not None:
        selected = set(all_stages) - _expand_stages(skip, all_stages, "--skip")
    else:
        selected = set(all_stages)
    if args.input_zarrs is not None and len(selected) > 1:
        # --input-zarrs always replaced the load stage
        selected.discard("load")
    stages = tuple(stage for stage in all_stages if stage in selected)
    if not stages:
        raise ArmoorError("No stage left to run.")
    indices = [all_stages.index(stage) for stage in stages]
    if indices != list(range(indices[0], indices[-1] + 1)):
        raise ArmoorError(
            f"The stages to run must be consecutive, got {', '.join(stages)} "
            f"out of {', '.join(all_stages)}."
        )

    # Input of the first stage
    previous = all_stages[indices[0] - 1] if indices[0] else None
    given = {"load": from_load, "coloc": from_coloc, "output": from_output}
    if previous is not None and not given[previous]:
        raise ArmoorError(f"A run starting at the {stages[0]} stage needs --from-{previous}.")
    for stage, value in given.items():
        if value and stage != previous and not (stage == "load" and "load" in stages):
            raise ArmoorError(f"--from-{stage} is useless when the run starts at {stages[0]}.")
    if datasets is not None and "load" not in stages:
        raise ArmoorError("--datasets needs the load stage.")
    if otypes is not None and not {"output", "plot"} & set(stages):
        raise ArmoorError("--otypes needs the output or plot stage.")

    return StageRequest(
        stages=stages,
        from_load=from_load,
        from_coloc=from_coloc,
        from_output=from_output,
        datasets=datasets,
        otypes=otypes,
        nworkers=nworkers or DEFAULT_NWORKERS,
    )


def add_tbound_parser_arguments(parser: ArgumentParser) -> None:
    """Add tbound argument to argument parser.

    Adds a optional argument 'tbound' for specifying time bounds

    Parameters
    ----------
    parser : argparse.ArgumentParser
        The argument parser to which the input file argument will be added.
    """
    parser.add_argument(
        "--tbound",
        type=str,
        nargs=2,
        help="Time bounds: begin_date end_date",
    )


def add_input_parser_arguments(parser: ArgumentParser) -> None:
    """Add input file pattern argument to argument parser.

    Adds a positional argument 'fins' for specifying input file patterns,
    supporting glob patterns for multiple file selection.

    Parameters
    ----------
    parser : argparse.ArgumentParser
        The argument parser to which the input file argument will be added.

    Examples
    --------
    >>> from argparse import ArgumentParser
    >>> parser = ArgumentParser()
    >>> add_input_parser_arguments(parser)
    >>> args = parser.parse_args(['croco_*.zarr'])
    >>> print(args.fins)
    'croco_*.zarr'

    Notes
    -----
    The input file pattern supports standard glob patterns such as:
    - '*' for matching any characters
    - '?' for matching single characters
    - '[seq]' for matching any character in seq
    """
    parser.add_argument(
        "fins",
        type=str,
        help="Pattern of input file. Ex: croco_*.zarr",
    )


def add_output_parser_arguments(parser: ArgumentParser) -> None:
    """Add output file name argument to argument parser.

    Adds a positional argument 'fout' for specifying the output file path.

    Parameters
    ----------
    parser : argparse.ArgumentParser
        The argument parser to which the output file argument will be added.

    Examples
    --------
    >>> from argparse import ArgumentParser
    >>> parser = ArgumentParser()
    >>> add_output_parser_arguments(parser)
    >>> args = parser.parse_args(['output.zarr'])
    >>> print(args.fout)
    'output.zarr'
    """
    parser.add_argument(
        "fout",
        type=str,
        help="Name of the output file",
    )


def add_input_fmt_parser_arguments(parser: ArgumentParser) -> None:
    """Add input file format argument to argument parser.

    Adds an optional argument '--ifmt' for specifying the format of input files.
    This helps the system understand how to properly parse different model outputs.

    Parameters
    ----------
    parser : argparse.ArgumentParser
        The argument parser to which the input format argument will be added.

    Notes
    -----
    Supported input formats:

    - 'hycom' : HYCOM (HYbrid Coordinate Ocean Model) output format
    - 'cmems_model' : Copernicus Marine Environment Monitoring Service model format
    - 'croco' : CROCO (Coastal and Regional Ocean COmmunity model) output format
    - 'armoor' : ARMOOR internal/native format

    Examples
    --------
    >>> from argparse import ArgumentParser
    >>> parser = ArgumentParser()
    >>> add_input_fmt_parser_arguments(parser)
    >>> args = parser.parse_args(['--ifmt', 'croco'])
    >>> print(args.ifmt)
    'croco'
    """
    parser.add_argument(
        "--ifmt",
        type=str,
        default="sloop",
        choices=(
            "hycom",
            "cmems_model",
            "croco",
            "armoor",
            "cmems_insitu",
            "cora_insitu",
            "cmems_sst_l3",
            "cersat_sst_l3",
            "cmems_sst_l4",
            "cmems_alti_duacs",
            "sloop",
            "eddy_pet",
            "eddy_sacso",
            "eddy_shoot",
        ),
        help="Format of the input files (default: sloop)",
    )
    parser.add_argument(
        "--platform",
        type=str,
        choices=("argo", "drifter", "glider", "mooring"),
        default=None,
        help="Type of platform in case of in situ observation",
    )


def add_output_fmt_parser_arguments(parser: ArgumentParser) -> None:
    """Add output file format argument to argument parser.

    Adds an optional argument '--ofmt' for specifying the format of output files.
    Defaults to 'zarr' format for optimal performance with large datasets.

    Parameters
    ----------
    parser : argparse.ArgumentParser
        The argument parser to which the output format argument will be added.

    Notes
    -----
    Supported output formats:

    - 'zarr' : Zarr chunked array storage format (default)
        - Optimized for cloud storage and parallel I/O
        - Better compression and performance for large datasets
    - 'netcdf' : Network Common Data Form format
        - Traditional format, widely supported
        - Good for smaller datasets and legacy compatibility

    Examples
    --------
    >>> from argparse import ArgumentParser
    >>> parser = ArgumentParser()
    >>> add_output_fmt_parser_arguments(parser)
    >>> args = parser.parse_args(['--ofmt', 'netcdf'])
    >>> print(args.ofmt)
    'netcdf'
    >>>
    >>> # Default behavior
    >>> args = parser.parse_args([])
    >>> print(args.ofmt)
    'zarr'
    """
    parser.add_argument(
        "--ofmt",
        type=str,
        default="zarr",
        choices=("netcdf", "zarr"),
        help="Format of the output files",
    )


def add_io_parser_arguments(parser: ArgumentParser) -> None:
    """Add all input/output related arguments to argument parser.

    This is a convenience function that adds input file pattern, input format,
    output file name, and output format arguments to the parser in a single call.
    Ensures consistent I/O argument handling across different CLI commands.

    Parameters
    ----------
    parser : argparse.ArgumentParser
        The argument parser to which all I/O arguments will be added.

    Examples
    --------
    >>> from argparse import ArgumentParser
    >>> parser = ArgumentParser(description="Process oceanographic data")
    >>> add_io_parser_arguments(parser)
    >>> args = parser.parse_args([
    ...     'input_*.nc',           # fins (positional)
    ...     '--ifmt', 'croco',      # input format
    ...     'output.zarr',          # fout (positional)
    ...     '--ofmt', 'zarr'        # output format
    ... ])
    >>> print(f"Input: {args.fins}, Format: {args.ifmt}")
    Input: input_*.nc, Format: croco
    >>> print(f"Output: {args.fout}, Format: {args.ofmt}")
    Output: output.zarr, Format: zarr

    Notes
    -----
    The order of arguments added is:
    1. Input file pattern (positional)
    2. Input format (optional)
    3. Output file name (positional)
    4. Output format (optional, defaults to 'zarr')
    """
    add_input_parser_arguments(parser)
    add_input_fmt_parser_arguments(parser)
    add_output_parser_arguments(parser)
    add_output_fmt_parser_arguments(parser)


def add_refinput_parser_arguments(parser: ArgumentParser) -> None:
    """Add reference input file pattern argument to argument parser."""
    parser.add_argument(
        "ref_fins",
        type=str,
        help="Pattern of reference input file. Ex: croco_*.zarr",
    )


def add_refinput_fmt_parser_arguments(parser: ArgumentParser) -> None:
    """Add reference input file format argument to argument parser."""
    parser.add_argument(
        "--ref-ifmt",
        type=str,
        choices=(
            "hycom",
            "cmems_model",
            "croco",
            "armoor",
            "cmems_insitu",
            "cora_insitu",
            "cmems_sst_l3",
            "cersat_sst_l3",
            "cmems_sst_l4",
            "cmems_alti_duacs",
        ),
        help="Format of the input files",
    )
    parser.add_argument(
        "--ref-platform",
        type=str,
        choices=("argo", "drifter", "glider", "mooring"),
        default=None,
        help="Type of platform in case of in situ observation",
    )


def add_comp_io_parser_arguments(parser: ArgumentParser) -> None:
    """Add all input/output related arguments to argument colocation/comparison parser."""
    add_refinput_parser_arguments(parser)
    add_refinput_fmt_parser_arguments(parser)
    add_input_parser_arguments(parser)
    add_input_fmt_parser_arguments(parser)
    add_output_parser_arguments(parser)
    add_output_fmt_parser_arguments(parser)


def add_dask_nworkers_parser_arguments(parser: ArgumentParser) -> None:
    """Add dask argument to argument parser.

    Adds an optional argument '--dask-nworkers' for specifying n_workers dask.

    Parameters
    ----------
    parser : argparse.ArgumentParser
        The argument parser to which the output format argument will be added.
    """
    parser.add_argument(
        "--dask-nworkers",
        type=int,
        default=4,
        help="Number of workers of a Dask LocalCluster",
    )


def add_dask_processes_parser_arguments(parser: ArgumentParser) -> None:
    """Add dask argument to argument parser.

    Adds an optional argument '--dask-processes' for specifying n_workers dask.

    Parameters
    ----------
    parser : argparse.ArgumentParser
        The argument parser to which the output format argument will be added.
    """
    parser.add_argument(
        "--dask-processes",
        type=str2bool,
        default=False,
        help="Use dask processes: True/False",
    )


def add_dask_memorylimit_parser_arguments(parser: ArgumentParser) -> None:
    """Add dask argument to argument parser.

    Adds an optional argument '--dask-memorylimit' for specifying n_workers dask.

    Parameters
    ----------
    parser : argparse.ArgumentParser
        The argument parser to which the output format argument will be added.
    """
    parser.add_argument(
        "--dask-memorylimit",
        type=str,
        default=None,
        help="Memory_limit per worker of a Dask LocalCluster",
    )


def add_dask_dashboardaddress_parser_arguments(parser: ArgumentParser) -> None:
    """Add dask argument to argument parser.

    Adds an optional argument '--dask-dashboardaddress' for specifying n_workers dask.

    Parameters
    ----------
    parser : argparse.ArgumentParser
        The argument parser to which the output format argument will be added.
    """
    parser.add_argument(
        "--dask-dashboardaddress",
        type=str,
        default=":8787",
        help="Dashboard adress of a Dask LocalCluster",
    )


def add_dask_localdirectory_parser_arguments(parser: ArgumentParser) -> None:
    """Add dask argument to argument parser.

    Adds an optional argument '--dask-localdirectory' for specifying tempory dask directory.

    Parameters
    ----------
    parser : argparse.ArgumentParser
        The argument parser to which the output format argument will be added.
    """
    parser.add_argument(
        "--dask-localdirectory",
        type=str,
        default="/tmp",  # nosec B108
        help="Path of the temporary dask directory.",
    )


def add_dask_parser_arguments(parser: ArgumentParser) -> None:
    """Add all dask related arguments to argument parser."""
    add_dask_nworkers_parser_arguments(parser)
    add_dask_processes_parser_arguments(parser)
    add_dask_memorylimit_parser_arguments(parser)
    add_dask_dashboardaddress_parser_arguments(parser)
    add_dask_localdirectory_parser_arguments(parser)


def save_output(
    ds: xr.Dataset, fout: str, ofmt: str = "zarr", scheduler: Optional[str] = None
) -> None:
    """Save xarray Dataset to file in specified format.

    Saves the provided xarray Dataset to the specified output path using
    the requested format. Supports both NetCDF and Zarr formats with
    format-specific optimizations.

    Parameters
    ----------
    ds : xarray.Dataset
        The dataset to be saved to disk.
    fout : str
        Output file path. Should include appropriate extension for the format.
    ofmt : {'zarr', 'netcdf'}, default 'zarr'
        Output file format. Zarr is recommended for large datasets due to
        better compression and chunking capabilities.

    Raises
    ------
    ValueError
        If ofmt is not one of the supported formats ('zarr', 'netcdf').
    IOError
        If there are issues writing to the specified output path.

    Examples
    --------
    >>> import xarray as xr
    >>> import numpy as np
    >>>
    >>> # Create sample dataset
    >>> data = np.random.rand(100, 50, 25)
    >>> ds = xr.Dataset({
    ...     'temperature': (['time', 'lat', 'lon'], data),
    ...     'coords': {
    ...         'time': range(100),
    ...         'lat': np.linspace(-90, 90, 50),
    ...         'lon': np.linspace(-180, 180, 25)
    ...     }
    ... })
    >>>
    >>> # Save as zarr (default)
    >>> save_output(ds, 'output.zarr')
    >>>
    >>> # Save as netcdf
    >>> save_output(ds, 'output.nc', ofmt='netcdf')

    Notes
    -----
    - For zarr format, uses optimized variable-by-variable saving via `to_zarr()`
    - For netcdf format, uses standard xarray `to_netcdf()` method
    - Zarr format is preferred for large datasets due to better performance
    """
    import dask
    from dask.diagnostics import ProgressBar
    from armoor.io import write_dataset_to_zarr, write_dataset_to_netcdf

    logger.info(f"Saving {fout}")
    if ofmt == "zarr":
        write_job = write_dataset_to_zarr(
            ds,
            fout,
            mode="w",
            consolidated=True,
            compute=False,
        )
    elif ofmt == "netcdf":
        write_job = write_dataset_to_netcdf(ds, fout, compute=False)
    else:
        raise ValueError(f"Unsupported output format: {ofmt}. Use 'zarr' or 'netcdf'.")
    # Use dask.config.set so the scheduler override propagates into
    # write_job.compute() → dask.compute() without needing to thread
    # kwargs through _BundledZarrWrite / _BundledNetcdfWrite.
    cfg = {"scheduler": scheduler} if scheduler else {}
    with dask.config.set(cfg):
        with ProgressBar():
            write_job.compute()


@contextmanager
def open_decode_materialized(
    fins: str, ifmt: str, platform: Optional[str] = None
) -> Iterator[xr.Dataset]:
    """Open+decode input files, materializing non-'armoor' formats first.

    Some downstream operations (interpolation, filtering) need dask-backed,
    chunked arrays; `open_decode` output for non-'armoor' formats isn't
    guaranteed to be, so it's round-tripped through a temporary zarr store
    to force materialization. The temporary store is removed on exit.
    """
    import shutil
    import xarray as xr
    from armoor.data.open_decode import open_decode

    ds = open_decode(fins, ifmt, platform=platform)
    if ifmt != 'armoor':
        # "threads" deadlocks intermittently: xarray's netCDF4/zarr write
        # lock is a CombinedLock over several process-global locks, and
        # multiple dask worker threads doing I/O concurrently can block on
        # each other acquiring them; "synchronous" (single thread, no lock
        # contention possible) doesn't.
        save_output(ds, "tmp.zarr", ofmt="zarr", scheduler="synchronous")
        ds.close()
        ds = xr.open_dataset("tmp.zarr")
    try:
        yield ds
    finally:
        if ifmt != 'armoor':
            shutil.rmtree("tmp.zarr", ignore_errors=True)


def to_zarr(ds: xr.Dataset, fout: str) -> None:
    """Save xarray Dataset to zarr format with optimized memory usage.

    Saves each data variable separately to zarr format with automatic chunking,
    which optimizes memory usage for large datasets. Variables are written
    incrementally to avoid loading the entire dataset into memory.

    Parameters
    ----------
    ds : xarray.Dataset
        The dataset to be saved to zarr format.
    fout : str
        Output zarr store path (directory path, not file).

    Examples
    --------
    >>> import xarray as xr
    >>> import numpy as np
    >>>
    >>> # Create large dataset
    >>> temp_data = np.random.rand(365, 180, 360)
    >>> salt_data = np.random.rand(365, 180, 360) * 35
    >>>
    >>> ds = xr.Dataset({
    ...     'temperature': (['time', 'lat', 'lon'], temp_data),
    ...     'salinity': (['time', 'lat', 'lon'], salt_data)
    ... })
    >>>
    >>> to_zarr(ds, 'ocean_data.zarr')

    Notes
    -----
    Memory optimization strategy:

    - Each variable is processed individually to minimize memory footprint
    - Automatic chunking is applied for optimal I/O performance
    - First variable uses write mode ('w'), subsequent use append mode ('a')
    - Variable datasets are explicitly deleted after writing to free memory
    - Zarr encoding is obtained via `get_zarr_encoding()` for optimal storage

    The function logs progress for each variable being written, which is useful
    for monitoring the processing of large datasets.

    See Also
    --------
    get_zarr_encoding : Function to get optimal zarr encoding parameters
    save_output : Higher-level function that calls this for zarr format
    """
    ds = ds.chunk(chunks="auto")
    for ivar, var_name in enumerate(ds.data_vars):
        logger.info(f"Writing variable '{var_name}' to {fout}")

        # Select single variable to minimize memory usage
        var_ds = ds[var_name]
        # var_ds = var_ds.chunk('auto')

        # First variable overwrites, subsequent append
        mode = "w" if ivar == 0 else "a"

        var_ds.to_zarr(
            store=fout,
            mode=mode,
            # encoding=encoding[var_name]
            compute=False,
        )
        # Explicit cleanup to free memory
        del var_ds


def get_dask_args(args: Namespace) -> tuple:
    """Extract the ``--dask-*`` CLI args into the tuple `main_*` functions expect.

    Parameters
    ----------
    args : argparse.Namespace
        Parsed CLI args, carrying `dask_nworkers`/`dask_processes`/
        `dask_memorylimit`/`dask_dashboardaddress`/`dask_localdirectory`.

    Returns
    -------
    tuple
        ``(n_workers, processes, memory_limit, dashboard_address, local_directory)``.
    """
    dask_dashboardaddress = args.dask_dashboardaddress
    if dask_dashboardaddress == "None":
        dask_dashboardaddress = None
    return (
        args.dask_nworkers,
        args.dask_processes,
        args.dask_memorylimit,
        dask_dashboardaddress,
        args.dask_localdirectory,
    )


def configure_dask_scheduler(kw_dask: tuple) -> None:
    """Configure dask's local (non-distributed) scheduler from parsed
    --dask-* CLI args -- shared by armoor-data and armoor-comp-* so both
    stay in sync.

    "processes" gives each worker its own independent process (and its
    own independent numba/OpenMP runtime instance, with nothing shared to
    race on); "threads" runs every worker in this one process, sharing a
    single numba threading-layer instance across them.
    """
    import dask

    dask.config.set(
        {
            'scheduler': 'processes' if kw_dask[1] else 'threads',
            'num_workers': kw_dask[0],
            'array.slicing.split_large_chunks': True,
            'optimization.fuse.active': True,
        }
    )
    configure_xoa_parallel(kw_dask[0])


#: Environment variables of the ``parallel`` options of xoa
XOA_PARALLEL_ENV = ("XOA_NUM_WORKERS", "XOA_NUM_KERNELS", "XOA_NUM_THREADS")


def configure_xoa_parallel(nworkers: int | None) -> None:
    """Let xoa run as many kernels at the same time as dask has workers.

    The lazy functions of xoa (horizontal and vertical regridding, sigma
    coordinates, dynamics...) run their dask blocks under a
    :class:`xoa.core.parallel.ParallelControl`, built from the ``parallel``
    options of xoa. By default, it lets only 2 blocks compute at the same
    time in a process, whatever the number of dask workers: since the armoor
    CLIs also limit numba to one thread (see `armoor.cli.main`), most of the
    ``nworkers`` dask threads would wait. The automatic number of kernels and
    of threads per kernel are kept, so xoa still runs a single kernel at a
    time with the numba workqueue threading layer, which does not support more.

    The ``XOA_NUM_*`` environment variables, when set, take precedence.

    Parameters
    ----------
    nworkers : int or None
        Number of dask workers. Nothing is done if it is not set.
    """
    import os

    if not nworkers:
        return
    if any(name in os.environ for name in XOA_PARALLEL_ENV):
        logger.info("xoa parallel options taken from the XOA_NUM_* environment variables")
        return
    import xoa

    xoa.set_options("parallel", num_workers=nworkers, num_kernels=0, num_threads=0)
    logger.debug(f"xoa parallel options: num_workers={nworkers}, automatic kernels and threads")


def check_insitu_platform(fmt: str, platform: Optional[str]) -> None:
    """Require ``--platform`` whenever ``fmt=cmems_insitu`` is used.

    Parameters
    ----------
    fmt : str
        Data format, as passed to ``--fmt``.
    platform : str or None
        Value of ``--platform``.

    Raises
    ------
    ArmoorError
        If `fmt` is "cmems_insitu" and `platform` is falsy.
    """
    if (fmt == "cmems_insitu") and not platform:
        raise ArmoorError(
            "`--platform` option is mandatory is case of specifying `cmems_insitu` format."
        )


@contextmanager
def armoor_cli_session(args: Namespace, *ifmt_platform_pairs: tuple) -> Iterator[None]:
    """Standard setup/teardown shared by every armoor-* CLI entry point.

    Configures logging, registers CF conventions, validates each
    (ifmt, platform) pair via `check_insitu_platform`, then yields inside
    a Dask `LocalCluster` + `Client` context sized from `args`.

    Parameters
    ----------
    args : argparse.Namespace
        Parsed CLI arguments (must carry the `--dask-*` options).
    *ifmt_platform_pairs : tuple of (str, str or None)
        One pair per input dataset needing validation, e.g.
        `(args.ifmt, args.platform)` or, for ref/prod pipelines,
        `(args.ref_ifmt, args.ref_platform), (args.ifmt, args.platform)`.
    """
    import dask.config
    from dask.distributed import Client, LocalCluster
    from armoor.io import setup_dask_client
    from armoor.data.open_decode import register_cf

    main_setup_logging(args)
    register_cf()
    for ifmt, platform in ifmt_platform_pairs:
        check_insitu_platform(ifmt, platform)

    kw_dask = get_dask_args(args)
    configure_xoa_parallel(kw_dask[0])
    with LocalCluster(**setup_dask_client(*kw_dask)) as cluster:
        with Client(cluster):
            # A live distributed.Client makes itself dask's ambient default
            # scheduler (dask.config['scheduler'] == 'dask.distributed') for
            # as long as it exists -- confirmed empirically, it overwrites
            # any 'scheduler' config value set before entering this `with`.
            # armoor.io.compute() nonetheless always runs its actual
            # write graphs through the plain local scheduler (bare
            # dask.compute(), no scheduler= reaching xarray). Left as-is,
            # xarray.backends.locks.get_write_lock() ambiently detects the
            # Client and hands a dask.distributed.Lock to a netCDF critical
            # section that the local scheduler executes; that lock's
            # acquire() then waits forever on a distributed semaphore that
            # nothing will ever release (no local worker holds the matching
            # distributed lease to release it) -- the exact deadlock seen in
            # test_armoor_woom.py hangs (diagnosed via py-spy on the stuck
            # armoor-filters-oceanvars process). Re-asserting the local
            # scheduler *inside* the Client context, for the whole command,
            # makes get_write_lock()'s resolution match how the graph is
            # actually executed.
            scheduler_name = "processes" if kw_dask[1] else "threads"
            with dask.config.set({"scheduler": scheduler_name}):
                yield
