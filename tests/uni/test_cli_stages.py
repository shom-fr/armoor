"""Unit tests for the stage options of armoor-data and armoor-comp-*:
--only/--skip, --from-*, --datasets, --otypes, and their use by the HPC waves."""

import json
import shlex
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest

from armoor import ArmoorError
from armoor.cli.io import StageRequest, get_stage_request
from armoor.cli.main import get_parser_comp_argo, get_parser_data


def _request(cli, data=False):
    parser = get_parser_data() if data else get_parser_comp_argo()
    positional = ["MZ", "x.cfg"] if data else ["MZ", "x.cfg", "20"]  # comp_argo: radius
    return get_stage_request(parser.parse_args([*positional, *shlex.split(cli)]))


@pytest.mark.parametrize(
    ("cli", "stages"),
    [
        ("", ("load", "coloc", "output", "plot")),
        ("--only load", ("load",)),
        ("--only comp --from-load a.json", ("coloc", "output")),
        ("--only load,comp", ("load", "coloc", "output")),
        ("--skip plot", ("load", "coloc", "output")),
        ("--skip load --from-load a.json", ("coloc", "output", "plot")),
        ("--only output,plot --from-coloc c.json", ("output", "plot")),
        ("--only plot --from-output o.json", ("plot",)),
        ("--skip load,coloc --from-coloc c.json", ("output", "plot")),
    ],
)
def test_comp_stages(cli, stages):
    assert _request(cli).stages == stages


@pytest.mark.parametrize(
    ("cli", "stages"),
    [
        ("", ("load", "output", "plot")),
        ("--skip load --from-load a.json", ("output", "plot")),
        ("--only output --from-load a.json", ("output",)),
    ],
)
def test_data_stages(cli, stages):
    assert _request(cli, data=True).stages == stages


@pytest.mark.parametrize(
    ("cli", "data", "match"),
    [
        ("--skip coloc", False, "consecutive"),
        ("--only load,output", False, "consecutive"),
        ("--only coloc", False, "needs --from-load"),
        ("--only output", False, "needs --from-coloc"),
        ("--only plot", False, "needs --from-output"),
        ("--skip load,coloc,output,plot", False, "No stage"),
        ("--only foo", False, "unknown stage"),
        ("--only comp", True, "unknown stage"),
        ("--from-output o.json", False, "useless"),
        ("--only plot --from-output o.json --datasets ARGO", False, "--datasets needs"),
        ("--only load --otypes maps", False, "--otypes needs"),
    ],
)
def test_invalid_stages(cli, data, match):
    with pytest.raises(ArmoorError, match=match):
        _request(cli, data=data)


def test_only_and_skip_exclusive():
    with pytest.raises(SystemExit):
        _request("--only load --skip plot")


def test_from_load_with_load_reuses():
    """--from-load with the load stage: reuse some loads, load the others."""
    request = _request("--from-load load_ARGO.json --datasets ARGO,croco1")
    assert request.stages[0] == "load"
    assert request.from_load == ["load_ARGO.json"]
    assert request.datasets == ["ARGO", "croco1"]


@pytest.mark.parametrize(
    ("cli", "expected"),
    [
        ("--filters-only", StageRequest(("load",))),
        ("--coloc-only", StageRequest(("load", "coloc"))),
        ("--no-plot", StageRequest(("load", "coloc", "output"))),
        ("--load-only ARGO", StageRequest(("load",), datasets=["ARGO"])),
        (
            "--plot-only maps --input-json o.json",
            StageRequest(("plot",), from_output=Path("o.json"), otypes=["maps"]),
        ),
        (
            "--no-plot --input-zarrs a.json,b.json",
            StageRequest(("coloc", "output"), from_load=["a.json", "b.json"]),
        ),
        (
            "--dask-nworkers 3 --dask-memorylimit auto",
            StageRequest(("load", "coloc", "output", "plot"), nworkers=3),
        ),
    ],
)
def test_deprecated_options(cli, expected, caplog):
    """The old options still work, with a deprecation warning."""
    assert _request(cli) == expected
    assert "deprecated" in caplog.text


# ---------------------------------------------------------------------------
# HPC waves
# ---------------------------------------------------------------------------


class _FakeManager:
    """Job manager that runs nothing but writes the JSON each job would write."""

    def __init__(self):
        self.commands = []

    def submit(self, script, opts):
        cmd = shlex.split(Path(script).read_text().splitlines()[-1])
        self.commands.append(cmd)
        jsonfile = Path(cmd[cmd.index("--jsonfile") + 1])
        stages = cmd[cmd.index("--only") + 1]
        if stages == "load":
            content = {"MZ1": [f"/{jsonfile.stem}.zarr"], "MZ2": []}
        elif stages.endswith("output"):
            content = {"maps": {cmd[1]: [f"/{cmd[1]}.zarr"]}}
        elif stages.endswith("coloc"):
            content = {cmd[1]: {"ref": {"prod": [f"/{cmd[1]}.zarr"]}}}
        else:
            content = [f"/{jsonfile.stem}.png"]
        jsonfile.write_text(json.dumps(content))
        return SimpleNamespace(name=opts["name"], wait=lambda: None)


@pytest.fixture
def run_hpc_with(tmp_path, monkeypatch):
    from armoor.cli import hpc

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(hpc, "_get_hpc_cfg", lambda *args: dict(hpc.HPC_DEFAULTS))
    monkeypatch.setattr(hpc, "_get_dataset_keys", lambda *args: ["ARGO", "glo12"])
    monkeypatch.setattr(hpc, "_get_otypes_from_cfg", lambda *args: ["maps", "mvprofiles"])
    monkeypatch.setattr(hpc, "_log_completed_jobs", lambda *args: None)

    def run(request):
        manager = _FakeManager()
        host = SimpleNamespace(get_jobmanager=lambda: manager, get_queue=lambda queue: queue)
        argv = ["armoor-comp-argo", "MZ1,MZ2", "x.cfg", "--hosts-cfg", "h.cfg", "-j", "2"]
        hpc.run_hpc(
            host,
            "background",
            "x.cfg",
            "m.cfg",
            ["MZ1", "MZ2"],
            "comp_argo",
            tmp_path / "final.json",
            request,
            argv,
            run_dir=tmp_path / "run",
        )
        jobs = [(cmd[cmd.index("--only") + 1], cmd) for cmd in manager.commands]
        return jobs, json.loads((tmp_path / "final.json").read_text())

    return run


def test_hpc_all_stages(run_hpc_with):
    jobs, final = run_hpc_with(StageRequest(("load", "coloc", "output", "plot")))
    assert [stages for stages, _ in jobs] == ["load"] * 2 + ["coloc,output"] * 2 + ["plot"] * 2
    for _, cmd in jobs:
        assert "--hosts-cfg" not in cmd
    load_cmd = jobs[0][1]
    assert load_cmd[load_cmd.index("--datasets") + 1] == "ARGO"
    assert "-j" not in load_cmd  # always the CPUs of the job
    comp_cmd = jobs[2][1]
    assert comp_cmd[1] == "MZ1"
    from_load = comp_cmd[comp_cmd.index("--from-load") + 1].split(",")
    assert [Path(path).name for path in from_load] == ["load_ARGO.json", "load_glo12.json"]
    plot_cmd = jobs[4][1]
    assert plot_cmd[plot_cmd.index("--otypes") + 1] == "maps"
    assert plot_cmd[plot_cmd.index("--from-output") + 1].endswith("outputs_all.json")
    assert final == ["/plots_maps.png", "/plots_mvprofiles.png"]


def test_hpc_only_load(run_hpc_with):
    jobs, final = run_hpc_with(StageRequest(("load",), datasets=["glo12"]))
    assert [stages for stages, _ in jobs] == ["load"]
    assert final == {"MZ1": ["/load_glo12.zarr"], "MZ2": []}


def test_hpc_only_coloc(run_hpc_with, tmp_path):
    reused = tmp_path / "load_ARGO.json"
    reused.write_text("{}")
    jobs, final = run_hpc_with(StageRequest(("coloc",), from_load=[str(reused)]))
    assert [stages for stages, _ in jobs] == ["coloc", "coloc"]
    assert final == {
        "MZ1": {"ref": {"prod": ["/MZ1.zarr"]}},
        "MZ2": {"ref": {"prod": ["/MZ2.zarr"]}},
    }


def test_hpc_from_coloc_skip_plot(run_hpc_with, tmp_path):
    jobs, final = run_hpc_with(
        StageRequest(("output",), from_coloc=tmp_path / "coloc.json", otypes=["maps"])
    )
    assert [stages for stages, _ in jobs] == ["output", "output"]
    cmd = jobs[0][1]
    assert cmd[cmd.index("--from-coloc") + 1] == str(tmp_path / "coloc.json")
    assert cmd[cmd.index("--otypes") + 1] == "maps"
    assert final == {"maps": {"MZ1": ["/MZ1.zarr"], "MZ2": ["/MZ2.zarr"]}}


def test_hpc_reuse_some_loads(run_hpc_with, tmp_path):
    reused = tmp_path / "load_ARGO.json"
    reused.write_text("{}")
    jobs, _ = run_hpc_with(
        StageRequest(("load", "coloc", "output", "plot"), from_load=[str(reused)])
    )
    loads = [cmd for stages, cmd in jobs if stages == "load"]
    assert [cmd[cmd.index("--datasets") + 1] for cmd in loads] == ["glo12"]
    comp = next(cmd for stages, cmd in jobs if stages == "coloc,output")
    assert comp[comp.index("--from-load") + 1].split(",")[0] == str(reused)


def test_hpc_only_plot(run_hpc_with, tmp_path):
    outputs = tmp_path / "outputs.json"
    jobs, final = run_hpc_with(StageRequest(("plot",), from_output=outputs, otypes=["mvprofiles"]))
    assert [stages for stages, _ in jobs] == ["plot"]
    assert jobs[0][1][jobs[0][1].index("--from-output") + 1] == str(outputs)
    assert final == ["/plots_mvprofiles.png"]


@pytest.mark.parametrize(("cli", "nworkers"), [("", 4), ("-j 8", 8), ("--dask-nworkers 3", 3)])
def test_nworkers_default(cli, nworkers):
    import dask

    from armoor.cli.io import configure_dask_scheduler

    request = _request(cli, data=True)
    assert request.nworkers == nworkers
    with dask.config.set({}), _xoa_parallel_options():
        configure_dask_scheduler(request.kw_dask)
        assert dask.config.get("num_workers") == nworkers


@contextmanager
def _xoa_parallel_options():
    """Restore the parallel options of xoa on exit, without XOA_NUM_* variables."""
    import xoa

    from armoor.cli.io import XOA_PARALLEL_ENV

    with pytest.MonkeyPatch.context() as mp:
        for name in XOA_PARALLEL_ENV:
            mp.delenv(name, raising=False)
        with xoa.set_options("parallel", **xoa.get_options()["parallel"]):
            yield


def test_xoa_parallel_follows_nworkers():
    import xoa

    from armoor.cli.io import configure_xoa_parallel

    with _xoa_parallel_options():
        configure_xoa_parallel(8)
        opts = xoa.get_options()["parallel"]
        assert (opts["num_workers"], opts["num_kernels"], opts["num_threads"]) == (8, 0, 0)


@pytest.mark.parametrize("nworkers", [None, 0])
def test_xoa_parallel_without_nworkers(nworkers):
    import xoa

    from armoor.cli.io import configure_xoa_parallel

    with _xoa_parallel_options():
        before = dict(xoa.get_options()["parallel"])
        configure_xoa_parallel(nworkers)
        assert xoa.get_options()["parallel"] == before


def test_xoa_parallel_env_wins(monkeypatch):
    import xoa

    from armoor.cli.io import configure_xoa_parallel

    with _xoa_parallel_options():
        before = dict(xoa.get_options()["parallel"])
        monkeypatch.setenv("XOA_NUM_WORKERS", "3")
        configure_xoa_parallel(8)
        assert xoa.get_options()["parallel"] == before
