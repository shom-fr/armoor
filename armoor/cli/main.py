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
from armoor.cli.io import add_dask_parser_arguments, add_comp_parser_arguments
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
    add_comp_parser_arguments(parser, has_coloc=False, default_jsonfile='ncs_filter.json')

    return parser


def main_data_pipeline(
    cfgfile: Path,
    metafile: Path,
    metazones: list[str],
    jsonfile: Path,
    request,
    data_args: dict = {},
) -> None:
    """Run stages of the armoor-data pipeline: load, output, plot.

    Also the entry point of the HPC jobs (`armoor.cli.hpc.run_hpc`), which
    each run a part of the stages.

    Parameters
    ----------
    cfgfile : Path
        Path to the data.ini-schema data/outputs configuration file.
    metafile : Path
        Path to the metazones.ini-schema metazone configuration file.
    metazones : list of str
        Metazone names to process.
    jsonfile : Path
        Output JSON: the input of the next stage when the run stops before
        plotting, else the list of the generated files.
    request : armoor.cli.io.StageRequest
        Stages to run and their inputs.
    data_args : dict, optional
        Extra arguments (currently just ``tbound``).
    """
    from armoor.data.load import load_datasets

    def output(zarr, metazones, outputs):
        from armoor.data.output import main_output

        zarr_outputs = main_output(zarr, metazones, outputs)
        if not zarr_outputs:
            if any(isinstance(v, dict) for v in outputs.values()):
                logger.info(
                    "No output produced: every output sub-section was rejected "
                    "(see messages above). Interpolated data is available in data/interp/"
                )
            else:
                logger.info(
                    "No output sub-section defined. Interpolated data is available in data/interp/"
                )
        return zarr_outputs

    def plot(zarr_outputs, metazones, outputs, kw_dask):
        from armoor.data.plot import main_plot

        return main_plot(zarr_outputs, metazones, outputs, kw_dask=kw_dask)

    _run_pipeline(
        DATA_INI,
        cfgfile,
        metafile,
        metazones,
        "data",
        jsonfile,
        request,
        check_kwargs=data_args,
        load=lambda cfg_data, mzs: load_datasets(cfg_data, mzs, "data"),
        coloc=None,
        output=output,
        plot=plot,
    )


def _dispatch_data(parser):
    """Common dispatch logic for the armoor-data entry point."""
    from armoor.cli.io import get_stage_request

    _init_heavy()
    args = parser.parse_args()
    main_setup_logging(args)

    if not args.cfgfile.exists():
        raise ArmoorError(f"File not found: {args.cfgfile}.")

    request = get_stage_request(args)
    data_args = {"tbound": args.tbound}

    scheduler, host = _detect_scheduler(args.hosts_cfg)
    if scheduler != "background":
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
            request,
            sys.argv,
            ini_schema=DATA_INI,
            stage1_label="output",
        )
        return

    main_data_pipeline(
        args.cfgfile,
        args.metazonesfile,
        args.metazones,
        args.jsonfile,
        request,
        data_args=data_args,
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


def _absolute_paths(obj):
    """Return `obj` with every path made absolute, in nested dicts and lists."""
    if isinstance(obj, dict):
        return {key: _absolute_paths(value) for key, value in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_absolute_paths(value) for value in obj]
    return str(Path(obj).resolve())


def _read_json(path, option):
    try:
        with open(path) as f:
            return json.load(f)
    except FileNotFoundError:
        raise ArmoorError(f"{option}: file not found: {path}") from None


def _read_load_jsons(paths, metazones, func_comp):
    """Read the zarr paths of the metazones from load JSON files."""
    from armoor.data.load import StagedDataset

    zarr = []
    for path in paths:
        content = _read_json(path, "--from-load")
        for mz_name in metazones:
            # A JSON round-trip strips the StagedDataset attributes: re-wrap
            # the paths so that the next stages have rich objects again.
            zarr.extend(
                StagedDataset(p, metazone=mz_name, comp_func=func_comp, stage="load")
                for p in content.get(mz_name, [])
            )
    return zarr


def _reused_dataset_keys(paths):
    """Return the dataset keys of the load JSON files named load_<key>.json."""
    return {
        Path(path).stem.removeprefix("load_")
        for path in paths or []
        if Path(path).name.startswith("load_")
    }


def _load_json(zarr):
    """Return the load JSON content ``{metazone: [zarr]}`` of loaded paths."""
    mz_paths = {}
    for nc in zarr or []:
        if nc is None:
            continue
        mz_name = getattr(nc, "metazone", None) or Path(nc).parts[2]
        mz_paths.setdefault(mz_name, []).append(str(Path(nc).resolve()))
    return mz_paths


def _select_outputs(outputs, otypes):
    """Keep the [outputs] sub-sections of the given output types."""
    outputs = outputs.copy()
    if otypes is None:
        return outputs
    found = set()
    for key in list(outputs):
        if isinstance(outputs[key], dict):
            if outputs[key].get("otype") in otypes:
                found.add(outputs[key].get("otype"))
            else:
                del outputs[key]
    for otype in otypes:
        if otype not in found:
            logger.warning(f"--otypes: no {otype!r} sub-section in [outputs].")
    return outputs


def _write_netcdf_list(jsonfile, zarrs, ofmt):
    """Convert zarr stores to NetCDF if asked by [outputs] fmt, and list them."""
    if "netcdf" not in ofmt:
        return
    from armoor.io import zarrs2netcdfs

    path = Path(jsonfile).with_suffix(".netcdf.json")
    _write_json(path, zarrs2netcdfs([str(z) for z in zarrs]))
    logger.info(f"Find the list of NetCDF files in: {path}")


def _run_pipeline(
    ini,
    cfgfile,
    metafile,
    metazones,
    func_comp,
    jsonfile,
    request,
    check_kwargs,
    load,
    coloc,
    output,
    plot,
):
    """Run the stages of a request, see `main_comp` and `main_data_pipeline`.

    Parameters
    ----------
    ini : str
        Schema of the configuration file.
    check_kwargs : dict
        Keyword arguments of `check_metazones_in`.
    load, coloc, output, plot : callable or None
        The stages: ``load(cfg_data, metazones)``, ``coloc(zarr, metazones)``
        (None if the pipeline has none), ``output(zarr, metazones, outputs)``
        and ``plot(zarr_outputs, metazones, outputs, kw_dask)``.
    """
    from xoa.cfgm import ConfigManager

    from armoor.cli.io import configure_dask_scheduler
    from armoor.misc import dict_to_list

    configure_dask_scheduler(request.kw_dask)

    logger.info("Initial diagnostic:")
    monitor_performance()
    start_time = time.time()

    cfg = ConfigManager(ini).load(str(cfgfile))
    if not cfg:
        raise ArmoorError("Data section empty: Check [data] in your cfgfile.")
    ofmt = cfg["outputs"].get("fmt") or []
    outputs = _select_outputs(cfg.get("outputs", {}), request.otypes)
    jsonfile = str(jsonfile).format(func_comp=func_comp)
    metazones = check_metazones_in(
        metazones, ConfigManager(METAZONES_INI).load(str(metafile)), **check_kwargs
    )
    logger.info(f"Stages: {', '.join(request.stages)}")

    def done(content, zarrs=None):
        _write_json(jsonfile, content)
        if zarrs is not None:
            _write_netcdf_list(jsonfile, zarrs, ofmt)
        logger.info(f"Find the list of generated files in: {jsonfile}")
        logger.info(f"Execution time: {time.time() - start_time:.1f} seconds")
        logger.info("Final diagnostic:")
        monitor_performance()

    # --- load ---
    data = None
    if "load" in request.stages:
        keys = request.datasets or list(cfg["data"])
        unknown = [key for key in keys if key not in cfg["data"]]
        if unknown:
            raise ArmoorError(f"--datasets: unknown dataset(s) {unknown}, see [data].")
        reused = _reused_dataset_keys(request.from_load)
        to_load = {key: cfg["data"][key] for key in keys if key not in reused}
        for key in keys:
            if key in reused:
                logger.info(f"Dataset {key!r}: load reused from --from-load")
        data = _read_load_jsons(request.from_load or [], metazones, func_comp)
        if to_load:
            logger.info(f"Loading {len(to_load)} dataset(s) × {len(metazones)} metazone(s)")
            data += [z for z in load(to_load, metazones) or [] if z is not None]
        if request.last == "load":
            return done(_load_json(data), zarrs=data)
    elif request.from_load:
        data = _read_load_jsons(request.from_load, metazones, func_comp)

    # --- coloc ---
    if coloc is not None and "coloc" in request.stages:
        data = coloc(data, metazones)
        if request.last == "coloc":
            return done(_absolute_paths(data), zarrs=dict_to_list(data))
    elif coloc is not None and request.from_coloc is not None:
        data = _read_json(request.from_coloc, "--from-coloc")

    # --- output ---
    if "output" in request.stages:
        zarr_outputs = output(data, metazones, outputs)
        if not zarr_outputs:
            return
        if request.last == "output":
            return done(zarr_outputs)
    else:
        zarr_outputs = _read_json(request.from_output, "--from-output")
        if request.otypes is not None:
            zarr_outputs = {k: v for k, v in zarr_outputs.items() if k in request.otypes}

    # --- plot ---
    png_paths = []
    if "png" in ofmt:
        png_paths = plot(zarr_outputs, metazones, outputs, request.kw_dask)
    elif request.stages == ("plot",):
        logger.warning("Only the plot stage requested but 'png' not in outputs fmt: nothing to do.")
        return
    zarr_list = dict_to_list(zarr_outputs)
    if png_paths:
        done(png_paths)
    elif "netcdf" in ofmt:
        from armoor.io import zarrs2netcdfs

        done(zarrs2netcdfs([str(z) for z in zarr_list]))
    else:
        done([str(z) for z in zarr_list])


def main_comp(
    cfgfile: Path,
    metafile: Path,
    metazones: list[str],
    func_comp: str,
    jsonfile: Path,
    request,
    comp_args: dict = {},
) -> None:
    """Run stages of an armoor-comp-* pipeline: load, coloc, output, plot.

    Also the entry point of the HPC jobs (`armoor.cli.hpc.run_hpc`), which
    each run a part of the stages.

    Parameters
    ----------
    cfgfile : Path
        Path to the comp.ini-schema configuration file.
    metafile : Path
        Path to the metazones.ini-schema metazone configuration file.
    metazones : list of str
        Metazone names to process.
    func_comp : str
        Comparison type, e.g. ``"comp_argo"``.
    jsonfile : Path
        Output JSON: the input of the next stage when the run stops before
        plotting, else the list of the generated files.
    request : armoor.cli.io.StageRequest
        Stages to run and their inputs.
    comp_args : dict, optional
        Extra arguments of the comparison (radius, qc, tbound, ...).
    """
    from armoor.comp.comparison import get_comparison
    from armoor.data.load import load_datasets

    def coloc(zarr, metazones):
        from armoor.comp.coloc import main_coloc

        return main_coloc(zarr, metazones, func_comp)

    def output(zarr_coloc, metazones, outputs):
        from armoor.comp.output import main_output

        return main_output(zarr_coloc, metazones, outputs, func_comp, **comp_args)

    def plot(zarr_outputs, metazones, outputs, kw_dask):
        from armoor.comp.plot import main_plot

        return main_plot(zarr_outputs, metazones, func_comp, cfg_outputs=outputs, kw_dask=kw_dask)

    _run_pipeline(
        COMP_INI,
        cfgfile,
        metafile,
        metazones,
        func_comp,
        jsonfile,
        request,
        check_kwargs=dict(func_param=get_comparison(func_comp).metazone_params, **comp_args),
        load=lambda cfg_data, mzs: load_datasets(cfg_data, mzs, func_comp),
        coloc=coloc,
        output=output,
        plot=plot,
    )


def _dispatch_comp(func_comp, parser, kw_comp_factory):
    """Common dispatch logic for all main_comp_* entry points."""
    from armoor.cli.io import get_stage_request

    _init_heavy()
    args = parser.parse_args()
    main_setup_logging(args)

    if not args.cfgfile.exists():
        raise ArmoorError(f"File not found: {args.cfgfile}.")

    kw_comp = kw_comp_factory(args)
    request = get_stage_request(args)

    scheduler, host = _detect_scheduler(args.hosts_cfg)
    if scheduler != "background":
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
            request,
            sys.argv,
            ini_schema=COMP_INI,
            stage1_label="comp",
        )
        return

    main_comp(
        args.cfgfile,
        args.metazonesfile,
        args.metazones,
        func_comp,
        args.jsonfile,
        request,
        comp_args=kw_comp,
    )


def get_parser_comp_models() -> ArgumentParser:
    """Get parser for models comparison."""
    # Setup argument parser
    parser = ArgumentParser(
        description="Compare models outputs.",
        formatter_class=ArmoorArgumentHelpFormatter,
    )
    add_logging_parser_arguments(parser)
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
        description="Compare sst satellite with model outputs.",
        formatter_class=ArmoorArgumentHelpFormatter,
    )
    add_logging_parser_arguments(parser)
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
    add_comp_parser_arguments(parser)
    return parser


def main_comp_alti() -> None:
    """Compare altimetry reference with other products."""
    _dispatch_comp("comp_alti", get_parser_comp_alti(), lambda args: {"tbound": args.tbound})


def get_parser_comp_argo() -> ArgumentParser:
    """Get parser for argo comparison."""
    # Setup argument parser
    parser = ArgumentParser(
        description="Compare argo data with model outputs.",
        formatter_class=ArmoorArgumentHelpFormatter,
    )
    add_logging_parser_arguments(parser)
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
        description="Compare mooring data with model outputs.",
        formatter_class=ArmoorArgumentHelpFormatter,
    )
    add_logging_parser_arguments(parser)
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
        description="Compare drifter data with model outputs.",
        formatter_class=ArmoorArgumentHelpFormatter,
    )
    add_logging_parser_arguments(parser)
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
