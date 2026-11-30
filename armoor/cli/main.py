"""Command-line interface for armoor.

Heavy imports (dask.distributed, cartopy, scipy, xoa, …) are deferred to
the functions that actually need them so that CLI startup is fast even on
slow HPC parallel file-systems.
"""

import os

# Limit OpenMP/BLAS/numba to 1 thread per process. Must happen before
# numpy/numba are imported anywhere: numba's threading layer in particular
# is a lazily-initialized, process-wide singleton sized by NUMBA_NUM_THREADS
# (default os.cpu_count()) at first use, not by later numba.set_num_threads()
# calls -- unset, concurrent dask worker threads racing into the first call
# to a parallel=True numba kernel (e.g. gsw/xoa.regrid.regrid1d, see
# armoor.interp.vinterp) can each try to spin up a pool sized to every
# CPU on the node, exhausting the job's thread/process limit.
# Parallelism is achieved via multiple processes (dask workers), not threads.
os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("MKL_NUM_THREADS", "1")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("NUMBA_NUM_THREADS", "1")

import json
import logging
import time
from argparse import ArgumentParser
from pathlib import Path
from typing import Optional

from argparse import ArgumentDefaultsHelpFormatter, RawDescriptionHelpFormatter

from armoor import ArmoorError
from armoor.misc import comma_separated, parse_coords, parse_qc_tuple


from armoor.cli import FILTERS_INI, COMP_INI, DATA_INI, METAZONES_INI, BULL_INI
from armoor.cli.io import add_dask_parser_arguments, get_dask_args, add_comp_parser_arguments
from armoor.cli.log import add_logging_parser_arguments, main_setup_logging


class ArmoorArgumentHelpFormatter(RawDescriptionHelpFormatter, ArgumentDefaultsHelpFormatter):
    pass


logger = logging.getLogger(__name__)


_heavy_done = False


def _init_heavy():
    """One-time lazy initialisation of heavy dependencies."""
    global _heavy_done
    if _heavy_done:
        return
    _heavy_done = True
    import os

    for var in ('OMP_NUM_THREADS', 'MKL_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'NUMBA_NUM_THREADS'):
        os.environ.setdefault(var, '1')

    logging.getLogger('distributed').setLevel(logging.ERROR)
    import armoor  # noqa: F401 — registers all xarray accessors
    from xoa.cfgm import register_validation_functions

    register_validation_functions(coordinates=parse_coords)


_SUBSECTION_PRIMARY_KEY = {
    "trange_seq": "tfreq",
    "vlevel": "vname",
    "vrange": "vname",
    "vfreq": "vname",
    "bathy": "path",
    "section": "dx",
}


def check_metazones_in(
    metazones_arg: list, metazones_cfg: dict, func_param: Optional[list] = None, **kwargs
) -> dict:
    """Check if all metazone-names given in command-line are present in cfgfile.

    This function checks if all elements of the first list are present in the
    second list. If any element from the first list is not found in the second
    list, it raises a ValueError.

    Parameters
    ----------
    metazones_arg : list
        List of metazones given in the command-line.
    metazones_cfg:
        List of metazones given in the cfgfile.
    func_param: list
        List of parameters available regarding the current functionnality.

    Raises
    ------
    ValueError: If any element of list1 is not found in list2.
    """
    metazones_bad = []
    for metazone in metazones_arg:
        if metazone not in metazones_cfg:
            metazones_bad.append(metazone)
    if len(metazones_bad) > 0:
        raise ArmoorError(f"Missing metazones in cfgfile: {metazones_bad}.")
    if kwargs:
        for metazone in metazones_arg:
            for k, v in kwargs.items():
                if v is not None:
                    metazones_cfg[metazone].update({k: v})
    metazones = {}
    for metazone in metazones_arg:
        # Subsections (trange_seq/vlevel/vrange/vfreq/bathy) are always
        # materialized by configobj.validate(), filled with None sub-keys,
        # even when the metazone never configures them. Drop them here so
        # "key absent" still means "not configured" for every check below
        # and every downstream consumer, and convert the ones that are
        # configured from configobj.Section to a plain dict.
        for key, primary in _SUBSECTION_PRIMARY_KEY.items():
            value = metazones_cfg[metazone].get(key)
            if isinstance(value, dict):
                if value.get(primary) is None:
                    del metazones_cfg[metazone][key]
                else:
                    metazones_cfg[metazone][key] = dict(value)
        if (metazones_cfg[metazone].get("tfreq") is not None) & (
            metazones_cfg[metazone].get("thours") is not None
        ):
            raise ArmoorError(f"`tfreq` and `thours` cannot be configured together in {metazone}")
        if (metazones_cfg[metazone].get("trange_seq") is not None) & (
            metazones_cfg[metazone].get("tbound") is None
        ):
            raise ArmoorError(f"`trange_seq` argument needs `tbound` in {metazone}.")
        for k, v in metazones_cfg[metazone].items():
            if v is None:
                del metazones_cfg[metazone][k]
        metazones[metazone] = metazones_cfg[metazone]
    if func_param:
        for metazone_name, metazone_param in metazones.items():
            for k, v in metazone_param.items():
                if (k != "name") and (k not in func_param):
                    logger.warning(
                        f"{k} cannot be defined to use this functionnality.\n"
                        f"{k} is removed to run this functionnality."
                    )
                    del metazones[metazone_name][k]
                # if (k == "polygon") and ("href" in metazone_param.keys()):
                #     metazones[metazone_name].update({
                #         "polygon_dilat": metazones[metazone_name].get("polygon")
                #         })
                #     del metazones[metazone_name]["polygon"]
    return metazones


def get_parser_filters() -> ArgumentParser:
    """Get parser for filtering."""
    # Setup argument parser
    parser = ArgumentParser(
        description="Apply filters over metazones.",
        formatter_class=ArmoorArgumentHelpFormatter,
    )
    add_logging_parser_arguments(parser)
    add_dask_parser_arguments(parser)
    parser.add_argument('metazones', type=comma_separated, help="List of metazone to be processed.")
    parser.add_argument('cfgfile', type=Path, help="Path of the configuration file.")
    parser.add_argument(
        '-m',
        '--metazonesfile',
        type=Path,
        help="Path of the configuration file dedicated to the description of metazones.",
        default="metazones.cfg",
    )
    parser.add_argument(
        '--jsonfile', type=Path, help="Path of the output json file.", default='ncs_filter.json'
    )

    return parser


def main_filters() -> None:
    """Apply filters over metazones."""
    import dask
    from xoa.cfgm import ConfigManager
    from armoor.io import zarrs2netcdfs
    from armoor.data.load import load_datasets

    _init_heavy()

    dask.config.set(
        {
            'scheduler': 'threads',
            'array.slicing.split_large_chunks': True,
            'optimization.fuse.active': True,
        }
    )

    # Get parser
    parser = get_parser_filters()

    # Parse
    args = parser.parse_args()

    # Setup logging
    main_setup_logging(args)

    # Load configuration
    if not args.cfgfile.exists():
        raise ArmoorError(f"File not found: {args.cfgfile}.")

    cfg = ConfigManager(FILTERS_INI).load(str(args.cfgfile))
    metazones = ConfigManager(METAZONES_INI).load(str(args.metazonesfile))

    metazones = check_metazones_in(args.metazones, metazones)

    logger.info(f"Processing {len(cfg['data'])} datasets × {len(metazones)} metazones")

    zarrs = load_datasets(cfg["data"], metazones, None)
    ncs = zarrs2netcdfs(zarrs)

    with open(args.jsonfile, 'w') as f:
        json.dump(ncs, f, indent=4)

    logger.info(f"Find the list of NetCDF files in: {args.jsonfile}")


def get_parser_data() -> ArgumentParser:
    """Get parser for data."""
    # Setup argument parser
    parser = ArgumentParser(
        description="Plot and compute on data.",
        formatter_class=ArmoorArgumentHelpFormatter,
    )
    add_logging_parser_arguments(parser)
    add_dask_parser_arguments(parser)
    add_comp_parser_arguments(parser, has_coloc=False, default_jsonfile='ncs_filter.json')

    return parser


def main_data_pipeline(
    cfgfile: Path,
    metafile: Path,
    metazones: list[str],
    jsonfile: Path,
    ofilter: bool,
    no_plot: bool,
    plot_only: Optional[str],
    input_json: Optional[Path],
    kw_dask: tuple,
    data_args: dict = {},
    load_only: Optional[str] = None,
    input_zarrs: Optional[list[str]] = None,
) -> None:
    """Run (a stage of) the armoor-data pipeline: load, output, plot.

    Also serves as the per-wave worker entry point for the HPC pipeline
    (`armoor.cli.hpc.run_hpc`) via the `load_only`/`input_zarrs`/`no_plot`/
    `plot_only` arguments — same contract as `main_comp`, minus the
    colocation stage (armoor-data has no coloc step; any interpolation
    happens inside `load_datasets` itself, same as outside HPC mode).

    Parameters
    ----------
    cfgfile : Path
        Path to the data.ini-schema data/outputs configuration file.
    metafile : Path
        Path to the metazones.ini-schema metazone configuration file.
    metazones : list of str
        Metazone names to process.
    jsonfile : Path
        Output path for the final JSON listing generated files.
    ofilter : bool
        If True, stop after loading and write netcdf outputs.
    no_plot : bool
        If True, skip plotting (HPC Wave-1 mode: compute outputs only).
    plot_only : str or None
        If set, skip load/output and only plot this otype from
        `input_json` (HPC Wave-3 mode).
    input_json : Path or None
        Zarr-outputs JSON to read from when `plot_only` is set.
    kw_dask : tuple
        Dask configuration arguments (n_workers, ...).
    data_args : dict, optional
        Extra arguments (currently just ``tbound``).
    load_only : str or None, optional
        If set, only load this dataset key for all metazones and write its
        zarr paths JSON (HPC Wave-0 mode).
    input_zarrs : list of str or None, optional
        Pre-loaded dataset JSONs to read from instead of calling
        `load_datasets` (HPC Wave-1 mode).

    Returns
    -------
    None
        Results are written to `jsonfile` (and to zarr/netcdf/png files on
        disk); nothing is returned.
    """
    from xoa.cfgm import ConfigManager
    from armoor.io import zarrs2netcdfs
    from armoor.misc import dict_to_list
    from armoor.cli.io import configure_dask_scheduler
    from armoor.data.load import load_datasets, StagedDataset

    configure_dask_scheduler(kw_dask)

    start_time = time.time()

    cfg = ConfigManager(DATA_INI).load(str(cfgfile))

    if not cfg:
        raise ArmoorError("Data section empty: Check [data] in your cfgfile.")

    ofmt = cfg["outputs"].get("fmt", [])
    jsonfile = str(jsonfile).format(func_comp="data")

    # --- plot-only mode: skip the full pipeline, read outputs from JSON ---
    if plot_only is not None:
        if input_json is None:
            raise ArmoorError("--plot-only requires --input-json.")
        if "png" not in ofmt:
            logger.warning("--plot-only requested but 'png' not in outputs fmt — nothing to do.")
            return
        from armoor.data.plot import main_plot as plot_data

        metas = ConfigManager(METAZONES_INI).load(str(metafile))
        metazones = check_metazones_in(metazones, metas, **data_args)
        with open(input_json) as f:
            zarr_outputs = json.load(f)
        if plot_only not in zarr_outputs:
            logger.warning(f"otype '{plot_only}' not found in {input_json} — skipping.")
            return
        png_paths = plot_data(
            {plot_only: zarr_outputs[plot_only]}, metazones, cfg.get("outputs"), kw_dask=kw_dask
        )
        if png_paths:
            _write_json(jsonfile, png_paths)
            logger.info(f"Find the list of generated files in: {jsonfile}")
        elapsed = time.time() - start_time
        logger.info(f"Execution time: {elapsed:.1f} seconds")
        return

    # --- Normal pipeline ---
    metas = ConfigManager(METAZONES_INI).load(str(metafile))
    metazones = check_metazones_in(metazones, metas, **data_args)

    if load_only is not None:
        # Wave 0 mode: load a single dataset for all metazones.
        dataset_cfg = {load_only: cfg["data"][load_only]}
        logger.info(f"Wave 0: loading dataset '{load_only}' × {len(metazones)} metazone(s)")
        ncouts = load_datasets(dataset_cfg, metazones, "data")
        mz_paths = {}
        for nc in ncouts or []:
            if nc is None:
                continue
            mz_name = getattr(nc, "metazone", None) or Path(nc).parts[2]
            mz_paths.setdefault(mz_name, []).append(str(Path(nc).resolve()))
        _write_json(jsonfile, mz_paths)
        return

    logger.info(f"Processing {len(cfg['data'])} datasets × {len(metazones)} metazones")

    if input_zarrs is not None:
        # Wave 1 mode: read pre-loaded zarrs, skip load_datasets
        mz_name = list(metazones.keys())[0]
        zarr = []
        for zarr_json in input_zarrs:
            try:
                with open(zarr_json) as f:
                    paths = json.load(f)
                zarr.extend(
                    StagedDataset(p, metazone=mz_name, comp_func="data", stage="load")
                    for p in paths.get(mz_name, [])
                )
            except FileNotFoundError:
                logger.warning(f"Input zarr JSON not found (skipping): {zarr_json}")
    else:
        zarr = load_datasets(cfg["data"], metazones, "data")

    if ofilter:
        zarr = [str(z) for z in zarr]
        ncs_outputs = zarrs2netcdfs(zarr)
        _write_json(jsonfile, ncs_outputs)
        return

    from armoor.data.output import main_output as output_data

    zarr_outputs = output_data(zarr, metazones, cfg.get("outputs", {}).copy())

    if not zarr_outputs:
        if any(isinstance(v, dict) for v in cfg.get("outputs", {}).values()):
            logger.info(
                "No output produced: every output sub-section was rejected "
                "(see messages above). "
                "Interpolated data is available in data/interp/"
            )
        else:
            logger.info(
                "No output sub-section defined. Interpolated data is available in data/interp/"
            )
        return

    if no_plot:
        # HPC sub-job: save nested dict {otype: {mz: [paths]}} for merge step
        _write_json(jsonfile, zarr_outputs)
    else:
        png_paths = []
        if "png" in ofmt:
            from armoor.data.plot import main_plot as plot_data

            png_paths = plot_data(zarr_outputs, metazones, cfg.get("outputs"), kw_dask=kw_dask)

        zarr_outputs = dict_to_list(zarr_outputs)
        if "png" in ofmt and png_paths:
            _write_json(jsonfile, png_paths)
        elif "netcdf" in ofmt:
            ncs_outputs = zarrs2netcdfs(zarr_outputs)
            _write_json(jsonfile, ncs_outputs)
        elif "zarr" in ofmt:
            _write_json(jsonfile, zarr_outputs)

    logger.info(f"Find the list of generated files in: {jsonfile}")

    elapsed = time.time() - start_time
    logger.info(f"Execution time: {elapsed:.1f} seconds")


def _dispatch_data(parser):
    """Common dispatch logic for the armoor-data entry point."""
    _init_heavy()
    args = parser.parse_args()
    main_setup_logging(args)

    if not args.cfgfile.exists():
        raise ArmoorError(f"File not found: {args.cfgfile}.")

    kw_dask = get_dask_args(args)
    data_args = {"tbound": args.tbound}

    hosts_cfg = getattr(args, "hosts_cfg", None)
    scheduler, host = _detect_scheduler(hosts_cfg)
    if (
        scheduler != "background"
        and not args.filters_only
        and not args.no_plot
        and args.plot_only is None
        and getattr(args, "load_only", None) is None
    ):
        from armoor.cli.hpc import run_hpc
        import sys

        run_hpc(
            host,
            scheduler,
            args.cfgfile,
            args.metazonesfile,
            args.metazones,
            "data",
            args.jsonfile,
            args.filters_only,
            False,
            data_args,
            kw_dask,
            sys.argv,
            ini_schema=DATA_INI,
            stage1_label="output",
            input_zarrs=getattr(args, "input_zarrs", None),
        )
        return

    main_data_pipeline(
        args.cfgfile,
        args.metazonesfile,
        args.metazones,
        args.jsonfile,
        args.filters_only,
        args.no_plot,
        args.plot_only,
        args.input_json,
        kw_dask,
        data_args=data_args,
        load_only=getattr(args, "load_only", None),
        input_zarrs=getattr(args, "input_zarrs", None),
    )


def main_data() -> None:
    """Process data over metazones."""
    _init_heavy()
    _dispatch_data(get_parser_data())


def _write_json(path, data):
    """Serialize data to JSON, converting Path objects to strings."""

    def _to_str(obj):
        if isinstance(obj, dict):
            return {k: _to_str(v) for k, v in obj.items()}
        if isinstance(obj, list):
            return [_to_str(x) for x in obj]
        return str(obj)

    with open(path, 'w') as f:
        json.dump(_to_str(data), f, indent=4)


def _detect_scheduler(hosts_cfg=None):
    """Detect the HPC scheduler via woom HostManager.

    Returns (scheduler_name, host) or ("background", None) if woom is
    unavailable or no hosts_cfg is provided.
    """
    if hosts_cfg is None:
        logger.info("No --hosts-cfg provided — running in background mode.")
        return "background", None
    try:
        import woom.hosts as whosts
    except ImportError:
        logger.info("woom not available — running in background mode.")
        return "background", None

    hosts_cfg = Path(hosts_cfg)
    if not hosts_cfg.exists():
        logger.warning(f"hosts.cfg not found: {hosts_cfg} — running in background mode.")
        return "background", None

    import fnmatch
    import socket

    fqdn = socket.getfqdn()
    hostname = socket.gethostname()
    logger.info(f"Detected FQDN: {fqdn!r}  (gethostname: {hostname!r})")

    try:
        mgr = whosts.HostManager()
        mgr.load_config(str(hosts_cfg))
    except Exception as e:
        logger.warning(
            f"Could not load woom host config from {hosts_cfg}: {type(e).__name__}: {e}\n"
            "Running in background mode. "
            "Check that your hosts.cfg format matches the installed woom version "
            f"(see docs/hosts.cfg.example for a reference template)."
        )
        return "background", None

    # Bypass infer_host() and Host.scheduler (both broken after configobj merge).
    # Read scheduler directly from the Section to avoid dict() defaulting issue.
    matched_name = None
    scheduler = "background"
    for name, section in mgr.config.items():
        if name == "local":
            continue
        patterns = section.get("patterns") or []
        if isinstance(patterns, str):
            patterns = [patterns]
        for test_name in (fqdn, hostname):
            for pattern in patterns:
                if fnmatch.fnmatch(test_name, pattern.strip()):
                    matched_name = name
                    scheduler = section.get("scheduler") or "background"
                    break
            if matched_name:
                break
        if matched_name:
            break

    host = mgr.get_host(matched_name or "local")

    if scheduler == "background":
        known_hosts = {
            name: list(section.get("patterns") or [])
            for name, section in mgr.config.items()
            if name != "local"
        }
        logger.info(
            f"Host not matched in {hosts_cfg} — running in background mode.\n"
            f"  FQDN tested     : {fqdn!r}\n"
            f"  hostname tested : {hostname!r}\n"
            f"  Known hosts     : {known_hosts}"
        )
    else:
        logger.info(f"HPC target detected: scheduler={scheduler!r}, host={matched_name!r}.")
    return scheduler, host


def main_comp(
    cfgfile: Path,
    metafile: Path,
    metazones: list[str],
    func_comp: str,
    jsonfile: Path,
    ofilter: bool,
    ocoloc: bool,
    no_plot: bool,
    plot_only: Optional[str],
    input_json: Optional[Path],
    kw_dask: tuple,
    comp_args: dict = {},
    load_only: Optional[str] = None,
    input_zarrs: Optional[list[str]] = None,
) -> None:
    """Run (a stage of) the armoor-comp-* pipeline: load, colocate, output, plot.

    Also serves as the per-wave worker entry point for the HPC pipeline
    (`armoor.cli.hpc.run_hpc`) via the `load_only`/`input_zarrs`/`no_plot`/
    `plot_only` arguments, which each activate a single-stage mode instead
    of running the full pipeline.

    Parameters
    ----------
    cfgfile : Path
        Path to the comp.ini-schema data/outputs configuration file.
    metafile : Path
        Path to the metazones.ini-schema metazone configuration file.
    metazones : list of str
        Metazone names to process.
    func_comp : str
        Comparison type identifier (e.g. ``"comp_sst"``).
    jsonfile : Path
        Output path for the final JSON listing generated files (may contain
        a ``{func_comp}`` placeholder).
    ofilter : bool
        If True, stop after filtering/loading and write netcdf outputs.
    ocoloc : bool
        If True, stop after colocation and write netcdf outputs.
    no_plot : bool
        If True, skip plotting (HPC Wave-1 mode: compute outputs only).
    plot_only : str or None
        If set, skip load/coloc/output and only plot this otype from
        `input_json` (HPC Wave-3 mode).
    input_json : Path or None
        Zarr-outputs JSON to read from when `plot_only` is set.
    kw_dask : tuple
        Dask configuration arguments (n_workers, ...).
    comp_args : dict, optional
        Extra comparison-specific arguments (e.g. ``qc``, ``tbound``,
        ``radius``, ``freq_drift``, ``period_drift``).
    load_only : str or None, optional
        If set, only load this dataset key for all metazones and write its
        zarr paths JSON (HPC Wave-0 mode).
    input_zarrs : list of str or None, optional
        Pre-loaded dataset JSONs to read from instead of calling
        `load_datasets` (HPC Wave-1 mode).

    Returns
    -------
    None
        Results are written to `jsonfile` (and to zarr/netcdf/png files on
        disk); nothing is returned.
    """
    from xoa.cfgm import ConfigManager
    from armoor.io import zarrs2netcdfs
    from armoor.misc import dict_to_list
    from armoor.cli.io import configure_dask_scheduler
    from armoor.comp.comparison import get_comparison
    from armoor.comp.coloc import main_coloc
    from armoor.data.load import load_datasets, StagedDataset

    configure_dask_scheduler(kw_dask)

    logger.info("Initial diagnostic:")
    monitor_performance()

    start_time = time.time()

    cfg = ConfigManager(COMP_INI).load(str(cfgfile))

    if not cfg:
        raise ArmoorError("Data section empty: Check [data] in your cfgfile.")

    ofmt = cfg["outputs"].get("fmt")
    jsonfile = str(jsonfile).format(**locals())

    # --- plot-only mode: skip the full pipeline, read outputs from JSON ---
    if plot_only is not None:
        if input_json is None:
            raise ArmoorError("--plot-only requires --input-json.")
        if "png" not in ofmt:
            logger.warning("--plot-only requested but 'png' not in outputs fmt — nothing to do.")
            return
        from armoor.comp.plot import main_plot as plot_comp

        metas = ConfigManager(METAZONES_INI).load(str(metafile))
        metazones = check_metazones_in(
            metazones, metas, func_param=get_comparison(func_comp).metazone_params
        )
        with open(input_json) as f:
            zarr_outputs = json.load(f)
        if plot_only not in zarr_outputs:
            logger.warning(f"otype '{plot_only}' not found in {input_json} — skipping.")
            return
        png_paths = plot_comp(
            {plot_only: zarr_outputs[plot_only]},
            metazones,
            func_comp,
            cfg_outputs=cfg["outputs"],
            kw_dask=kw_dask,
        )
        if png_paths:
            _write_json(jsonfile, png_paths)
            logger.info(f"Find the list of generated files in: {jsonfile}")
        elapsed = time.time() - start_time
        logger.info(f"Execution time: {elapsed:.1f} seconds")
        return

    # --- Normal pipeline ---
    metas = ConfigManager(METAZONES_INI).load(str(metafile))
    metazones = check_metazones_in(
        metazones, metas, func_param=get_comparison(func_comp).metazone_params, **comp_args
    )

    if load_only is not None:
        # Wave 0 mode: load a single dataset for all metazones.
        dataset_cfg = {load_only: cfg["data"][load_only]}
        logger.info(f"Wave 0: loading dataset '{load_only}' × {len(metazones)} metazone(s)")
        ncouts = load_datasets(dataset_cfg, metazones, func_comp)
        mz_paths = {}
        for nc in ncouts or []:
            if nc is None:
                continue
            mz_name = getattr(nc, "metazone", None) or Path(nc).parts[2]
            mz_paths.setdefault(mz_name, []).append(str(Path(nc).resolve()))
        _write_json(jsonfile, mz_paths)
        return

    logger.info(f"Processing {len(cfg['data'])} datasets × {len(metazones)} metazones")

    if input_zarrs is not None:
        # Wave 1 mode: read pre-loaded zarrs, skip load_datasets
        mz_name = list(metazones.keys())[0]
        zarr = []
        for zarr_json in input_zarrs:
            try:
                with open(zarr_json) as f:
                    paths = json.load(f)
                # JSON round-trip strips any StagedDataset attributes -- these
                # come back as plain strings, re-wrap them immediately so
                # downstream code (main_coloc) has rich objects again.
                zarr.extend(
                    StagedDataset(p, metazone=mz_name, comp_func=func_comp, stage="load")
                    for p in paths.get(mz_name, [])
                )
            except FileNotFoundError:
                logger.warning(f"Input zarr JSON not found (skipping): {zarr_json}")
    else:
        zarr = load_datasets(cfg["data"], metazones, func_comp)

    if ofilter:
        zarr = [str(z) for z in zarr]
        ncs_outputs = zarrs2netcdfs(zarr)
        _write_json(jsonfile, ncs_outputs)

    else:
        zarr_coloc = main_coloc(zarr, metazones, func_comp)

        if ocoloc:
            zarr_coloc = dict_to_list(zarr_coloc)
            zarr_coloc = [str(z) for z in zarr_coloc]
            ncs_outputs = zarrs2netcdfs(zarr_coloc)
            _write_json(jsonfile, ncs_outputs)

        else:
            from armoor.comp.output import main_output as output_comp

            zarr_outputs = output_comp(
                zarr_coloc, metazones, cfg.get("outputs"), func_comp, **comp_args
            )

            if no_plot:
                # HPC sub-job: save nested dict {otype: {mz: [paths]}} for merge step
                _write_json(jsonfile, zarr_outputs)
            else:
                png_paths = []
                if "png" in ofmt:
                    from armoor.comp.plot import main_plot as plot_comp

                    png_paths = plot_comp(
                        zarr_outputs,
                        metazones,
                        func_comp,
                        cfg_outputs=cfg.get("outputs"),
                        kw_dask=kw_dask,
                    )

                zarr_outputs = dict_to_list(zarr_outputs)
                if "png" in ofmt and png_paths:
                    _write_json(jsonfile, png_paths)
                elif "netcdf" in ofmt:
                    ncs_outputs = zarrs2netcdfs(zarr_outputs)
                    _write_json(jsonfile, ncs_outputs)
                elif "zarr" in ofmt:
                    _write_json(jsonfile, zarr_outputs)

    logger.info(f"Find the list of generated files in: {jsonfile}")

    elapsed = time.time() - start_time
    logger.info(f"Execution time: {elapsed:.1f} seconds")

    logger.info("Final diagnostic:")
    monitor_performance()


def _dispatch_comp(func_comp, parser, kw_comp_factory):
    """Common dispatch logic for all main_comp_* entry points."""
    _init_heavy()
    args = parser.parse_args()
    main_setup_logging(args)

    if not args.cfgfile.exists():
        raise ArmoorError(f"File not found: {args.cfgfile}.")

    kw_comp = kw_comp_factory(args)
    kw_dask = get_dask_args(args)

    hosts_cfg = getattr(args, "hosts_cfg", None)
    scheduler, host = _detect_scheduler(hosts_cfg)
    if (
        scheduler != "background"
        and not args.filters_only
        and not args.coloc_only
        and not args.no_plot
        and args.plot_only is None
        and getattr(args, "load_only", None) is None
    ):
        from armoor.cli.hpc import run_hpc
        import sys

        run_hpc(
            host,
            scheduler,
            args.cfgfile,
            args.metazonesfile,
            args.metazones,
            func_comp,
            args.jsonfile,
            args.filters_only,
            args.coloc_only,
            kw_comp,
            kw_dask,
            sys.argv,
            ini_schema=COMP_INI,
            stage1_label="comp",
            input_zarrs=getattr(args, "input_zarrs", None),
        )
        return

    main_comp(
        args.cfgfile,
        args.metazonesfile,
        args.metazones,
        func_comp,
        args.jsonfile,
        args.filters_only,
        args.coloc_only,
        args.no_plot,
        args.plot_only,
        args.input_json,
        kw_dask,
        comp_args=kw_comp,
        load_only=getattr(args, "load_only", None),
        input_zarrs=getattr(args, "input_zarrs", None),
    )


def get_parser_comp_models() -> ArgumentParser:
    """Get parser for models comparison."""
    # Setup argument parser
    parser = ArgumentParser(
        description="Compare models ouputs.",
        formatter_class=ArmoorArgumentHelpFormatter,
    )
    add_logging_parser_arguments(parser)
    add_dask_parser_arguments(parser)
    add_comp_parser_arguments(parser)

    return parser


def main_comp_models() -> None:
    """Compare a model reference with other products."""
    _dispatch_comp("comp_models", get_parser_comp_models(), lambda args: {"tbound": args.tbound})


def get_parser_comp_clim() -> ArgumentParser:
    """Get parser for climatology comparison."""
    parser = ArgumentParser(
        description="Compare 3D model outputs with an observed hydrological climatology.",
        formatter_class=ArmoorArgumentHelpFormatter,
    )
    add_logging_parser_arguments(parser)
    add_dask_parser_arguments(parser)
    add_comp_parser_arguments(parser)
    return parser


def main_comp_clim() -> None:
    """Compare model outputs with an observed climatology."""
    _dispatch_comp("comp_clim", get_parser_comp_clim(), lambda args: {"tbound": args.tbound})


def get_parser_comp_hydrosection() -> ArgumentParser:
    """Get parser for hydrological-section comparison."""
    parser = ArgumentParser(
        description="Compare 3D model outputs with observed hydrological sections (gliders, ODAR radiales).",
        formatter_class=ArmoorArgumentHelpFormatter,
    )
    add_logging_parser_arguments(parser)
    add_dask_parser_arguments(parser)
    add_comp_parser_arguments(parser)
    parser.add_argument(
        '--cgeo-ref',
        type=float,
        default=None,
        help=(
            "Reference sea pressure (dbar) for the geostrophic current "
            "normal to the section, i.e. the depth at which the "
            "geostrophic velocity is assumed to be zero. "
            "Default: 0 dbar (referenced to the sea surface)."
        ),
    )
    return parser


def main_comp_hydrosection() -> None:
    """Compare model outputs with observed hydrological sections (gliders)."""
    _dispatch_comp(
        "comp_hydrosection",
        get_parser_comp_hydrosection(),
        lambda args: {"tbound": args.tbound, "cgeo_ref": args.cgeo_ref},
    )


def get_parser_comp_sst() -> ArgumentParser:
    """Get parser for sst comparison."""
    # Setup argument parser
    parser = ArgumentParser(
        description="Compare sst satellite with model ouputs.",
        formatter_class=ArmoorArgumentHelpFormatter,
    )
    add_logging_parser_arguments(parser)
    add_dask_parser_arguments(parser)
    add_comp_parser_arguments(parser)
    parser.add_argument(
        '--qc',
        type=parse_qc_tuple,
        default=None,
        help="Tuple specifying quality tresholds, ex: ptemp,1,7",
    )
    return parser


def main_comp_sst() -> None:
    """Compare sst reference with other products."""
    _dispatch_comp(
        "comp_sst", get_parser_comp_sst(), lambda args: {"qc": args.qc, "tbound": args.tbound}
    )


def get_parser_comp_alti() -> ArgumentParser:
    """Get parser for alti comparison."""
    # Setup argument parser
    parser = ArgumentParser(
        description="Compare altimetry satellite products with model outputs.",
        formatter_class=ArmoorArgumentHelpFormatter,
    )
    add_logging_parser_arguments(parser)
    add_dask_parser_arguments(parser)
    add_comp_parser_arguments(parser)
    return parser


def main_comp_alti() -> None:
    """Compare altimetry reference with other products."""
    _dispatch_comp("comp_alti", get_parser_comp_alti(), lambda args: {"tbound": args.tbound})


def get_parser_comp_argo() -> ArgumentParser:
    """Get parser for argo comparison."""
    # Setup argument parser
    parser = ArgumentParser(
        description="Compare argo data with model ouputs.",
        formatter_class=ArmoorArgumentHelpFormatter,
    )
    add_logging_parser_arguments(parser)
    add_dask_parser_arguments(parser)
    add_comp_parser_arguments(parser)
    parser.add_argument(
        'radius',
        type=float,
        help="Radius (in km) of disk to filter model point around observation.",
    )
    parser.add_argument(
        '--qc',
        type=parse_qc_tuple,
        default=None,
        help="Tuple specifying quality tresholds, ex: ptemp,1,7",
    )

    return parser


def main_comp_argo() -> None:
    """Compare argo with other products."""
    _dispatch_comp(
        "comp_argo",
        get_parser_comp_argo(),
        lambda args: {"radius": args.radius, "qc": args.qc, "tbound": args.tbound},
    )


def get_parser_comp_mooring() -> ArgumentParser:
    """Get parser for mooring comparison."""
    # Setup argument parser
    parser = ArgumentParser(
        description="Compare mooring data with model ouputs.",
        formatter_class=ArmoorArgumentHelpFormatter,
    )
    add_logging_parser_arguments(parser)
    add_dask_parser_arguments(parser)
    add_comp_parser_arguments(parser)
    parser.add_argument(
        'radius',
        type=float,
        help="Radius (in km) of disk to filter model point around observation.",
    )
    parser.add_argument(
        '--qc',
        type=dict,
        default=None,
        help="Dictionnary specifying quality tresholds, ex: ptemp:1,7",
    )

    return parser


def main_comp_mooring() -> None:
    """Compare mooring with other products."""
    _dispatch_comp(
        "comp_mooring",
        get_parser_comp_mooring(),
        lambda args: {"radius": args.radius, "qc": args.qc, "tbound": args.tbound},
    )


def get_parser_comp_drifter() -> ArgumentParser:
    """Get parser for drifter comparison."""
    # Setup argument parser
    parser = ArgumentParser(
        description="Compare drifter data with model ouputs.",
        formatter_class=ArmoorArgumentHelpFormatter,
    )
    add_logging_parser_arguments(parser)
    add_dask_parser_arguments(parser)
    add_comp_parser_arguments(parser)
    parser.add_argument(
        'period',
        type=str,
        help="Time period of the particle integration (pandas period string). Ex: 1h, 6h, 1d",
    )
    parser.add_argument(
        'freq',
        type=str,
        help="Time frequency of trajectory comparison (pandas frequency string). Ex: 1h, 6h, 1d",
    )
    return parser


def main_comp_drifter() -> None:
    """Compare drifter trajectory with other products."""
    _dispatch_comp(
        "comp_drifter",
        get_parser_comp_drifter(),
        lambda args: {"period_drift": args.period, "freq_drift": args.freq, "tbound": args.tbound},
    )


def get_parser_bull() -> ArgumentParser:
    """Get parser for building bull."""
    # Setup argument parser
    parser = ArgumentParser(
        description="Build bull",
        formatter_class=ArmoorArgumentHelpFormatter,
    )
    add_logging_parser_arguments(parser)
    parser.add_argument('bullname', type=str, help="Name of html file generated.")
    parser.add_argument('cfgfile', type=Path, help="Path of the configuration file.")
    parser.add_argument('--period', type=str, help="Period covering bull.")
    parser.add_argument(
        '--fmt',
        type=str,
        default="html",
        choices=("html", "pdf"),
        nargs="*",
        help="Format of file generated.",
    )

    return parser


def main_bull() -> None:
    """Build bull."""
    from xoa.cfgm import ConfigManager
    from armoor.bull.build import Bull

    # Get parser
    parser = get_parser_bull()

    # Parse
    args = parser.parse_args()

    # Setup logging
    main_setup_logging(args)

    # Load configuration
    if not args.cfgfile.exists():
        raise ArmoorError(f"File not found: {args.cfgfile}.")

    cfg = ConfigManager(BULL_INI).load(str(args.cfgfile))

    if args.period:
        cfg["header"]["period"] = args.period
        if "summary" in cfg.keys():
            cfg["summary"]["period"] = args.period
    bull = Bull(cfg)
    bull_fmt = args.fmt
    bull_name = args.bullname
    for fmt in ("html", "pdf"):
        if fmt in bull_fmt:
            file = f"{bull_name}.{fmt}"
            if fmt == "html":
                bull.generate_html(file)
            else:
                bull.generate_pdf(file)


# Diagnostic helper to monitor system performance
def monitor_performance() -> None:
    """Monitor system performance."""
    try:
        import psutil

        # Memory
        memory = psutil.virtual_memory()
        swap = psutil.swap_memory()

        logger.info(f"Memory: {memory.percent:.1f}% used ({memory.available / 1e9:.1f}GB free)")
        logger.info(f"Swap: {swap.percent:.1f}% used ({swap.free / 1e9:.1f}GB free)")

        # CPU
        cpu_percent = psutil.cpu_percent(interval=1)
        logger.info(f"CPU: {cpu_percent:.1f}% used")

        # Alerts
        if memory.percent > 90:
            logger.warning("Critical memory usage (>90%)")
        if swap.percent > 50:
            logger.warning("High swap usage (>50%)")

    except ImportError:
        logger.debug("psutil not available")
    except Exception as e:
        logger.debug(f"Monitoring error: {e}")
