"""HPC job submission for armoor-comp-\* and armoor-data pipelines via woom.

The calling process supervises the full pipeline, waiting for each wave
before submitting the next:

- Wave 0 (LOAD): 1 job per dataset, loads all metazones, writes zarr
  paths JSON. For armoor-data this already includes interpolation, done
  if necessary (see armoor.data.load.load_datasets) -- there is no
  separate interp wave.
- Wave 1: N_metazones jobs in parallel, no plot. filter+coloc+output for
  armoor-comp-\* (stage1_label="comp"); filter+output only for
  armoor-data (stage1_label="output", no coloc stage).
- Wave 2 (MERGE): 1 job, merges per-metazone output JSONs.
- Wave 3 (PLOT): N_otypes jobs in parallel, one otype per job.
- Wave 4 (FINAL): in-process, writes the final user-facing JSON directly.

Each wave waits for the previous one to finish before submitting the next.
Only the waves of the requested stages run (``--only``/``--skip``, see
`armoor.cli.io.get_stage_request`): each job runs its own stages with
``--only`` and reads the JSON of the previous wave with ``--from-*``.

Sub-job logs are consolidated into the main log by _log_completed_jobs()
after each wave.

For local/background mode the same wave logic runs via woom's
BackgroundJobManager (each wave is parallel, then we wait before the next).
"""

import json
import logging
import subprocess  # nosec B404
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from armoor.cli import HPC_DEFAULTS

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------


def run_hpc(
    host: Any,
    scheduler: str,
    cfgfile: Path,
    metafile: Path,
    metazones_list: list[str],
    func_comp: str,
    jsonfile: Path,
    request,
    original_argv: list[str],
    run_dir: Optional[Path] = None,
    ini_schema: Optional[str] = None,
    stage1_label: str = "comp",
) -> None:
    """Run the stages of a request as HPC jobs, supervising all waves.

    Only the waves of the requested stages are submitted: Wave 0 for load,
    Wave 1 and 2 for coloc and output, Wave 3 for plot.

    Parameters
    ----------
    host : woom Host object
    scheduler : str  — "slurm", "pbspro" or "background"
    cfgfile, metafile : Path
    metazones_list : list of str
    func_comp : str
    jsonfile : Path — final output JSON path
    request : armoor.cli.io.StageRequest — stages to run and their inputs.
        Load JSON files of ``request.from_load`` named ``load_<dataset>.json``
        are reused instead of loading their dataset again.
    original_argv : list — sys.argv of the calling process
    run_dir : Path|None — working directory for job scripts and logs
    ini_schema : str — path to the .ini schema file (COMP_INI or DATA_INI)
    stage1_label : str — internal label for Wave 1 ("comp" for
        armoor-comp-\*, "output" for armoor-data), used for job/log names
        and to look up time_<label>/ncpus_<label> in the [hpc] section.
    """
    from armoor import ArmoorError

    # Resolve template placeholders in jsonfile (e.g. 'ncs_{func_comp}.json').
    jsonfile = Path(str(jsonfile).format(func_comp=func_comp))

    hpc_cfg = _get_hpc_cfg(cfgfile, ini_schema)
    timestamp = datetime.now().strftime("%Y%m%dT%H%M%S")
    workdir = Path.cwd()
    is_hpc = scheduler != "background"
    stages = request.stages
    mid_stages = [stage for stage in stages if stage in ("coloc", "output")]

    if run_dir is not None:
        run_dir = Path(run_dir)
    else:
        run_dir = workdir / f".armoor_hpc_{func_comp}_{timestamp}"
    run_dir.mkdir(parents=True, exist_ok=True)

    # Delegate submission and status querying to woom for all modes.
    manager = host.get_jobmanager()

    logger.info(
        f"HPC pipeline starting — scheduler={scheduler}, stages={','.join(stages)}, "
        f"run_dir={run_dir}"
    )

    # Collects (wave_label, job_name, status_name) tuples for the final summary.
    all_records = []

    def _submit(script, opts):
        """Submit one job via woom's job manager."""
        return manager.submit(str(script), opts)

    def _run_wave(jobs, wave_label):
        """Wait for the jobs of a wave, abort the pipeline if one failed."""
        if is_hpc:
            failed, statuses = _wait_hpc_jobs(jobs, wave_label)
            _log_completed_jobs(jobs, wave_label)
            for job in jobs:
                st = statuses.get(job)
                all_records.append((wave_label, job.name, st.name if st else "COMPLETED"))
            if failed:
                raise ArmoorError(
                    f"{wave_label} job(s) failed — aborting pipeline. "
                    f"Check stderr files in {run_dir}."
                )
        else:
            _wait_for_jobs(jobs)
            _log_completed_jobs(jobs, wave_label)
            for job in jobs:
                all_records.append((wave_label, job.name, "COMPLETED"))

    def _write_final(content):
        with open(jsonfile, "w") as f:
            json.dump(content, f, indent=4)
        logger.info(f"Pipeline complete — run_dir: {run_dir}")
        logger.info(f"Final JSON: {jsonfile}")

    mz_str = ",".join(metazones_list)
    try:
        # ------------------------------------------------------------------
        # Wave 0 : load jobs (1 per dataset, covering all metazones)
        # ------------------------------------------------------------------
        load_jsons = _check_load_jsons(request.from_load)
        if "load" in stages:
            dataset_keys = request.datasets or _get_dataset_keys(cfgfile, ini_schema)
            keys_to_load = _keys_to_load(dataset_keys, load_jsons)
            load_jobs = []
            for dkey in keys_to_load:
                subdir = run_dir / f"load_{dkey}"
                subdir.mkdir(exist_ok=True)
                load_json = run_dir / f"load_{dkey}.json"
                load_jsons.append(str(load_json))
                cmd = _build_stage_cmd(
                    original_argv,
                    mz_str,
                    ["load"],
                    load_json,
                    options={"--datasets": dkey},
                    # Always the CPUs allocated to the job
                    n_workers=_ncpus(hpc_cfg, "load"),
                    override_workers=True,
                )
                script = _write_script(
                    subdir, cmd, workdir=workdir, mem=_mem(hpc_cfg, "load", scheduler)
                )
                job = _submit(script, _opts(hpc_cfg, "load", dkey, host=host, subdir=subdir))
                load_jobs.append(job)
            if load_jobs:
                _run_wave(load_jobs, "Wave 0 (load)")
            if request.last == "load":
                merged = {}
                for path in load_jsons:
                    with open(path) as f:
                        for mz, paths in json.load(f).items():
                            merged.setdefault(mz, []).extend(paths)
                _write_final(merged)
                return

        # ------------------------------------------------------------------
        # Wave 1 : coloc and/or output jobs (no plot), 1 per metazone
        # Wave 2 : merge of their JSONs (in-process)
        # ------------------------------------------------------------------
        if mid_stages:
            inputs = {}
            if mid_stages[0] == "output" and func_comp != "data":
                inputs["--from-coloc"] = str(Path(request.from_coloc).resolve())
            else:
                # Each job receives all the load JSONs and picks its own
                # metazone's zarr paths from them at runtime.
                inputs["--from-load"] = ",".join(load_jsons)
            if request.otypes and "output" in mid_stages:
                inputs["--otypes"] = ",".join(request.otypes)
            last_mid = mid_stages[-1]
            comp_jobs = []
            stage_jsons = []
            for mz in metazones_list:
                subdir = run_dir / f"{stage1_label}_{mz}"
                subdir.mkdir(exist_ok=True)
                stage_json = run_dir / f"{last_mid}_{mz}.json"
                stage_jsons.append(stage_json)
                cmd = _build_stage_cmd(
                    original_argv,
                    mz,
                    mid_stages,
                    stage_json,
                    options=inputs,
                    # Mostly waiting for I/O: never less than the default (4)
                    n_workers=max(4, _ncpus(hpc_cfg, stage1_label)) if is_hpc else None,
                )
                script = _write_script(
                    subdir, cmd, workdir=workdir, mem=_mem(hpc_cfg, stage1_label, scheduler)
                )
                job = _submit(script, _opts(hpc_cfg, stage1_label, mz, host=host, subdir=subdir))
                comp_jobs.append(job)
            _run_wave(comp_jobs, f"Wave 1 ({stage1_label})")

            merged = {}
            for path in stage_jsons:
                if not path.exists():
                    logger.warning(f"Wave 2 merge: missing JSON {path}")
                    continue
                with open(path) as f:
                    content = json.load(f)
                if last_mid == "output":  # {otype: {mz: [paths]}}
                    for otype, mz_dict in content.items():
                        merged.setdefault(otype, {}).update(mz_dict)
                else:  # coloc: {mz: {ref: {prod: [paths]}}}
                    merged.update(content)
            merged_json = run_dir / (
                "outputs_all.json" if last_mid == "output" else "coloc_all.json"
            )
            with open(merged_json, "w") as f:
                json.dump(merged, f, indent=4)
            logger.info(f"Wave 2 merge: {len(stage_jsons)} JSONs -> {merged_json}")
            all_records.append(("Wave 2 (merge)", "merge", "COMPLETED"))
            if request.last == last_mid:
                _write_final(merged)
                return
        else:
            merged_json = Path(request.from_output).resolve()

        # ------------------------------------------------------------------
        # Wave 3 : plot jobs, 1 per otype
        # ------------------------------------------------------------------
        otypes = _get_otypes_from_cfg(cfgfile, ini_schema)
        if request.otypes:
            otypes = [otype for otype in otypes if otype in request.otypes]
        plot_jobs = []
        plot_output_jsons = []
        for otype in otypes:
            subdir = run_dir / f"plot_{otype}"
            subdir.mkdir(exist_ok=True)
            plot_json = run_dir / f"plots_{otype}.json"
            plot_output_jsons.append(plot_json)
            cmd = _build_stage_cmd(
                original_argv,
                mz_str,
                ["plot"],
                plot_json,
                options={"--otypes": otype, "--from-output": str(merged_json)},
                # One plotting process per CPU of the job
                n_workers=_ncpus(hpc_cfg, "plot") if is_hpc else None,
            )
            script = _write_script(
                subdir, cmd, workdir=workdir, mem=_mem(hpc_cfg, "plot", scheduler)
            )
            job = _submit(script, _opts(hpc_cfg, "plot", otype, host=host, subdir=subdir))
            plot_jobs.append(job)
        _run_wave(plot_jobs, "Wave 3 (plot)")

        # ------------------------------------------------------------------
        # Wave 4 : finalize — write final user-facing JSON (runs in-process)
        # ------------------------------------------------------------------
        # Use plot outputs (PNG paths) if Wave 3 ran, else Wave 2 zarr outputs.
        png_paths = []
        for pj in plot_output_jsons:
            if pj.exists():
                with open(pj) as f:
                    png_paths.extend(json.load(f))

        _finalize(merged_json, jsonfile, cfgfile, ini_schema, png_paths=png_paths or None)
        all_records.append(("Wave 4 (final)", "finalize", "COMPLETED"))

        logger.info(f"Pipeline complete — run_dir: {run_dir}")
        logger.info(f"Final JSON: {jsonfile}")

    finally:
        if all_records:
            _log_pipeline_summary(all_records, run_dir)


# ---------------------------------------------------------------------------
# Pipeline summary
# ---------------------------------------------------------------------------


def _log_pipeline_summary(records, run_dir):
    """Log a one-page summary of all pipeline jobs and their final status.

    Called in a finally block so it prints even when the pipeline aborts.

    Parameters
    ----------
    records : list of (wave_label, job_name, status_name)
    run_dir : Path
    """
    # woom JobStatus enum member names (JobStatus.X.name == "X")
    _FAIL_STATES = {"FAILED", "ERROR"}
    _CANCEL_STATES = {"KILLED", "TERMINATED"}  # KILLED = Slurm CANCELLED or sibling cancel

    col_wave = max((len(r[0]) for r in records), default=10)
    col_job = max((len(r[1]) for r in records), default=10)
    col_st = max((len(r[2]) for r in records), default=6)
    sep = f"{'─' * (col_wave + col_job + col_st + 7)}"

    lines = [
        "",
        "╔══ PIPELINE SUMMARY " + "═" * max(0, len(sep) - 20) + "╗",
        f"  {'Wave':<{col_wave}}  {'Job':<{col_job}}  {'Status':<{col_st}}",
        sep,
    ]

    n_ok = n_fail = n_cancel = 0
    prev_wave = None
    for wave, job, status in records:
        if prev_wave and wave != prev_wave:
            lines.append(sep)
        prev_wave = wave
        if status in _FAIL_STATES:
            marker = "✗"
            n_fail += 1
        elif status in _CANCEL_STATES:
            marker = "~"
            n_cancel += 1
        else:
            marker = "✓"
            n_ok += 1
        lines.append(f"  {wave:<{col_wave}}  {job:<{col_job}}  {marker} {status}")

    lines += [
        sep,
        f"  {n_ok} succeeded  |  {n_fail} failed  |  {n_cancel} cancelled",
        f"  run_dir: {run_dir}",
        "╚" + "═" * (len(sep) - 1) + "╝",
        "",
    ]

    for line in lines:
        logger.info(line)


# ---------------------------------------------------------------------------
# Job log collection
# ---------------------------------------------------------------------------


def _log_completed_jobs(jobs, wave_name):
    """Append each completed job's stdout and stderr to the main armoor logger.

    Called after a wave finishes so the orchestrator log contains the full
    execution trace of every sub-job in one consolidated place.
    stdout (job.out) and stderr (job.err) are separate files (see
    _write_script) and are replayed as two distinct sections, each wrapped
    in a clearly delimited header/footer block, so real tracebacks aren't
    buried in routine progress logging.

    Parameters
    ----------
    jobs : list of woom ScheduledJob
        Jobs whose output files to replay.
    wave_name : str
        Wave label used in the log section headers.

    Returns
    -------
    None
    """
    for job in jobs:
        try:
            files = job.files
        except AttributeError:
            continue
        for label, key in (("stdout", "out"), ("stderr", "err")):
            try:
                log_path = Path(files.get(key, ""))
            except TypeError:
                continue
            if not log_path.exists():
                continue
            content = log_path.read_text().strip()
            if not content:
                continue
            jobid = getattr(job, "jobid", "?")
            sep = "─" * 60
            logger.info(f"\n{sep}\n{wave_name} / {job.name}  (jobid={jobid})  [{label}]\n{sep}")
            for line in content.splitlines():
                logger.info(f"  {line}")
            logger.info(sep)


# ---------------------------------------------------------------------------
# Command reconstruction
# ---------------------------------------------------------------------------


def _redirect_log_file_to_devnull(argv):
    """Force sub-job file logging to /dev/null.

    Sub-job stdout/stderr are captured by the scheduler (job.out/job.err)
    and later replayed by _log_completed_jobs().  Writing to the shared
    armoor.log from parallel sub-jobs produces interleaved, unreadable output.

    Parameters
    ----------
    argv : list of str
        Sub-job command-line arguments, modified in place.

    Returns
    -------
    None
    """
    if "--log-file" in argv:
        i = argv.index("--log-file")
        argv[i + 1] = "/dev/null"
    else:
        argv.extend(["--log-file", "/dev/null"])


# Options of the pipeline that the jobs set themselves, with a value or
# without (see armoor.cli.io.add_comp_parser_arguments). --hosts-cfg is
# removed so that the jobs never re-trigger the HPC orchestrator.
_JOB_VALUE_OPTIONS = (
    "--only",
    "--skip",
    "--from-load",
    "--from-coloc",
    "--from-output",
    "--datasets",
    "--otypes",
    "--jsonfile",
    "--hosts-cfg",
    "--plot-only",
    "--input-json",
    "--input-zarrs",
    "--load-only",
)
_JOB_FLAG_OPTIONS = ("--filters-only", "--coloc-only", "--no-plot")
_WORKERS_OPTIONS = ("--nworkers", "-j", "--dask-nworkers")


def _strip_options(argv, value_options, flag_options=()):
    """Return `argv` without the given options, in the forms ``--opt value`` and ``--opt=value``."""
    stripped = []
    skip_next = False
    for arg in argv:
        if skip_next:
            skip_next = False
            continue
        name = arg.split("=")[0] if isinstance(arg, str) else arg
        if arg in flag_options:
            continue
        if name in value_options:
            skip_next = "=" not in arg
            continue
        if (
            "-j" in value_options
            and isinstance(arg, str)
            and arg.startswith("-j")
            and arg[2:].isdigit()
        ):
            continue
        stripped.append(arg)
    return stripped


def _has_option(argv, options):
    """Whether one of `options` is set in `argv`."""
    return any(
        isinstance(arg, str)
        and (arg.split("=")[0] in options or (arg.startswith("-j") and "-j" in options))
        for arg in argv
    )


def _build_stage_cmd(
    original_argv,
    mz,
    stages,
    output_json,
    options=None,
    n_workers=None,
    override_workers=False,
):
    """Reconstruct the CLI command of a job running some stages of the pipeline.

    Parameters
    ----------
    original_argv : list  — sys.argv from the orchestrator process
    mz : str              — single metazone name, or comma-joined list
    stages : list of str  — stages of the job (``--only``)
    output_json : Path    — JSON written by the job (``--jsonfile``)
    options : dict|None   — other options of the job, e.g. ``{"--from-load": "a.json,b.json"}``
    n_workers : int|None  — ``--nworkers`` of the job (the CPUs allocated to it)
    override_workers : bool — replace the ``--nworkers`` of the user, else
        only set it when the user did not

    Returns
    -------
    list of str — the reconstructed argument list
    """
    argv = list(original_argv)

    # argv[0]: use absolute path of the executable
    argv[0] = str(Path(argv[0]).resolve())

    # argv[1]: replace metazones with the target metazone(s)
    argv[1] = mz

    argv = _strip_options(argv, _JOB_VALUE_OPTIONS, _JOB_FLAG_OPTIONS)
    if override_workers:
        argv = _strip_options(argv, _WORKERS_OPTIONS)

    argv.extend(["--only", ",".join(stages), "--jsonfile", str(output_json)])
    for option, value in (options or {}).items():
        argv.extend([option, str(value)])
    if n_workers is not None and not _has_option(argv, _WORKERS_OPTIONS):
        argv.extend(["--nworkers", str(n_workers)])

    _redirect_log_file_to_devnull(argv)
    return argv


def _check_load_jsons(paths):
    """Return the absolute paths of the load JSON files given with --from-load."""
    from armoor import ArmoorError

    load_jsons = [str(Path(path).resolve()) for path in paths or []]
    for path in load_jsons:
        if not Path(path).is_file():
            raise ArmoorError(f"--from-load: file not found: {path}")
    return load_jsons


def _keys_to_load(dataset_keys, load_jsons):
    """Return the datasets to load, those of no ``load_<key>.json`` in `load_jsons`.

    Parameters
    ----------
    dataset_keys : list of str
        Keys of the datasets to load.
    load_jsons : list of str
        Load JSON files given with --from-load.

    Returns
    -------
    list of str
        Dataset keys to load in Wave 0, in the order of `dataset_keys`.
    """
    reused_keys = {
        Path(path).stem.removeprefix("load_")
        for path in load_jsons
        if Path(path).name.startswith("load_")
    }
    for dkey in dataset_keys:
        if dkey in reused_keys:
            logger.info(f"Dataset {dkey!r}: load reused from --from-load")
    return [dkey for dkey in dataset_keys if dkey not in reused_keys]


def _mem(hpc_cfg, stage, scheduler):
    """Return the memory request for a stage, or None.

    Priority: ``mem_<stage>`` > ``mem``. Only honoured for Slurm, where it is
    written as an ``#SBATCH --mem`` directive in the job script (woom does
    not pass any memory option to sbatch). Ignored with a warning otherwise.
    """
    mem = hpc_cfg.get(f"mem_{stage}") or hpc_cfg.get("mem")
    if not mem:
        return None
    if scheduler != "slurm":
        logger.warning(f"[hpc] mem={mem!r} ignored for scheduler {scheduler!r} (Slurm only).")
        return None
    return str(mem)


# Remove the staging directories of the job (see armoor.data.load) when it is
# killed: python does not run its own cleanup on SIGTERM or out-of-memory.
# TERM is trapped so that bash survives until the EXIT trap.
_STAGING_CLEANUP = """\
if [ -n "$SLURM_JOB_ID" ]; then
    trap : TERM
    trap 'rm -rf /dev/shm/armoor_"$SLURM_JOB_ID"_* "${TMPDIR:-/dev/shm}"/armoor_"$SLURM_JOB_ID"_*' EXIT
fi
"""


def _write_script(subdir, cmd, workdir=None, mem=None):
    """Write a bash job script in subdir and make it executable.

    stdout and stderr are left separate — the scheduler routes them to
    log_out (job.out) and log_err (job.err) respectively (see _opts()).

    Parameters
    ----------
    subdir : Path
        Directory to write ``job.sh`` into.
    cmd : list
        Command and arguments to run, joined with spaces.
    workdir : str or Path, optional
        Directory to ``cd`` into before running `cmd`.
    mem : str, optional
        Slurm memory request (e.g. ``"64G"``), written as an
        ``#SBATCH --mem`` directive, before any command so sbatch reads it.

    Returns
    -------
    Path
        Path to the written, executable script.
    """
    script = subdir / "job.sh"
    cmd_str = " ".join(str(c) for c in cmd)
    cd_line = f"cd {workdir}\n" if workdir else ""
    sbatch_lines = f"#SBATCH --mem={mem}\n" if mem else ""
    script.write_text(
        f"#!/bin/bash\n{sbatch_lines}# Generated by armoor — do not edit\n"
        f"{_STAGING_CLEANUP}{cd_line}{cmd_str}\n"
    )
    script.chmod(0o755)
    return script


def _finalize(merged_json, jsonfile, cfgfile, ini_schema, png_paths=None):
    """Write the final user-facing JSON.

    If png_paths is provided (Wave 3 ran), write those directly.
    Otherwise read merged_json ({otype: {mz: [zarr_paths]}}) and write
    zarr or netcdf paths depending on cfgfile [outputs] fmt.
    """
    if png_paths:
        with open(jsonfile, 'w') as f:
            json.dump(png_paths, f, indent=4)
        logger.info(f"Final JSON written to {jsonfile}")
        return

    from xoa.cfgm import ConfigManager
    from armoor.misc import dict_to_list

    with open(merged_json) as f:
        zarr_outputs = json.load(f)

    cfg = ConfigManager(ini_schema).load(str(cfgfile))
    ofmt = cfg['outputs'].get('fmt', 'zarr')
    flat = dict_to_list(zarr_outputs)

    if 'netcdf' in ofmt:
        from armoor.io import zarrs2netcdfs

        outputs = zarrs2netcdfs([str(p) for p in flat])
    else:
        outputs = [str(p) for p in flat]

    with open(jsonfile, 'w') as f:
        json.dump(outputs, f, indent=4)

    logger.info(f"Final JSON written to {jsonfile}")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _ncpus(hpc_cfg, stage):
    """Return the number of CPUs of a stage.

    Priority: user stage-specific > user general > default stage-specific >
    default general.
    """
    key = f"ncpus_{stage}"
    return hpc_cfg.get(key, hpc_cfg.get("ncpus", HPC_DEFAULTS.get(key, HPC_DEFAULTS["ncpus"])))


def _opts(hpc_cfg, stage, name, host=None, subdir=None):
    """Build the woom opts dict for a job."""
    time_key = f"time_{stage}"
    walltime = hpc_cfg.get(time_key, HPC_DEFAULTS.get(time_key, "01:00:00"))
    queue_generic = hpc_cfg.get("queue", HPC_DEFAULTS["queue"])
    ncpus = _ncpus(hpc_cfg, stage)
    queue = host.get_queue(queue_generic) if host is not None else queue_generic
    opts = {
        "name": f"armoor_{stage}_{name}",
        "queue": queue,
        "time": walltime,
        "ncpus": ncpus,
    }
    if subdir is not None:
        subdir = Path(subdir)
        opts["log_out"] = str(subdir / "job.out")
        opts["log_err"] = str(subdir / "job.err")
    return opts


def _cancel_hpc_job(job):
    """Cancel a scheduled job, with a plain ``scancel`` for Slurm.

    woom runs ``scancel --signal=...`` with TERM, which only reaches the job
    steps and not the batch script: the job goes on while being reported as
    terminated. A plain ``scancel`` ends the whole job (TERM then KILL).
    """
    if type(job.manager).__name__ == "SlurmJobManager":
        subprocess.run(["scancel", str(job.jobid)], check=True)  # nosec B603 B607
    else:
        job.cancel()


def _wait_hpc_jobs(jobs, wave_name, poll_interval=30):
    """Poll HPC jobs until all finish, cancelling siblings on first failure.

    When any job in the wave fails, all still-running siblings are cancelled
    immediately and the polling loop exits early.

    Parameters
    ----------
    jobs : list of woom ScheduledJob
    wave_name : str — label used in log messages
    poll_interval : int — seconds between scheduler queries

    Returns
    -------
    (failed, statuses) : list of failed jobs, dict job → JobStatus
    """
    from woom.job import JobStatus

    if not jobs:
        return [], {}

    pending = list(jobs)
    statuses = {job: None for job in jobs}
    logger.info(f"[{wave_name}] Monitoring {len(jobs)} job(s)…")

    while pending:
        still_running = []
        newly_failed = []
        for job in pending:
            try:
                status = job.query_status()
            except Exception as e:
                logger.warning(
                    f"[{wave_name}] Could not query status of job {job.name} ({job.jobid}): {e}"
                )
                still_running.append(job)
                continue

            statuses[job] = status
            if status.is_running() or status.is_unknown():
                still_running.append(job)
            elif status.has_failed() and not status.has_been_canceled():
                newly_failed.append(job)

        if newly_failed:
            failed_names = ", ".join(f"{j.name}({j.jobid})" for j in newly_failed)
            if still_running:
                logger.warning(
                    f"[{wave_name}] {len(newly_failed)} job(s) failed "
                    f"({failed_names}) — cancelling {len(still_running)} sibling(s)."
                )
                for job in still_running:
                    try:
                        _cancel_hpc_job(job)
                        logger.info(f"[{wave_name}] Cancelled job {job.name} ({job.jobid}).")
                    except Exception as e:
                        logger.warning(f"[{wave_name}] Could not cancel {job.name}: {e}")
                    statuses[job] = JobStatus.KILLED
            break

        if still_running:
            summary = ", ".join(f"{j.name}({j.jobid})" for j in still_running)
            logger.info(f"[{wave_name}] {len(still_running)}/{len(jobs)} still running: {summary}")
            time.sleep(poll_interval)
            pending = still_running
        else:
            break

    failed = [
        j
        for j in jobs
        if statuses[j] is not None
        and statuses[j].has_failed()
        and not statuses[j].has_been_canceled()
    ]
    if failed:
        lines = "\n".join(
            f"  {j.name} (jobid={j.jobid})  status={statuses[j].name}"
            f"  stderr → {getattr(j, 'files', {}).get('err', '?')}"
            for j in failed
        )
        logger.error(f"[{wave_name}] {len(failed)} job(s) FAILED:\n{lines}")
    else:
        logger.info(f"[{wave_name}] All {len(jobs)} job(s) completed successfully.")

    return failed, statuses


def _wait_for_jobs(jobs):
    """Wait for all background jobs to complete."""
    for job in jobs:
        job.wait()


def _get_hpc_cfg(cfgfile, ini_schema):
    """Read the [hpc] section from cfgfile, falling back to HPC_DEFAULTS."""
    try:
        from xoa.cfgm import ConfigManager

        cfg = ConfigManager(ini_schema).load(str(cfgfile))
        hpc = cfg.get("hpc")
        if hpc:
            merged = dict(HPC_DEFAULTS)
            merged.update({k: v for k, v in hpc.items() if v is not None})
            return merged
    except Exception:  # nosec B110
        pass
    return dict(HPC_DEFAULTS)


def _get_dataset_keys(cfgfile, ini_schema):
    """Return the list of dataset keys from the [data] section of cfgfile."""
    from xoa.cfgm import ConfigManager

    cfg = ConfigManager(ini_schema).load(str(cfgfile))
    return list(cfg["data"].keys())


def _get_otypes_from_cfg(cfgfile, ini_schema):
    """Return the list of otypes defined in the [outputs] section of cfgfile."""
    try:
        from xoa.cfgm import ConfigManager

        cfg = ConfigManager(ini_schema).load(str(cfgfile))
        outputs = cfg.get("outputs", {})
        otypes = []
        for key, section in outputs.items():
            if key == "fmt":
                continue
            if isinstance(section, dict):
                otype = section.get("otype")
                if otype:
                    otypes.append(otype)
        return list(dict.fromkeys(otypes))  # deduplicate preserving order
    except Exception as e:
        logger.warning(f"Could not read otypes from cfg: {e}")
        return []
