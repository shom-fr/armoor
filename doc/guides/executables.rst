.. _guide-executables:

Command-line executables, in depth
#####################################

:ref:`howtostart` lists every ``armoor-*`` command; :ref:`cliunit` and
:ref:`climeta` document each one's arguments. This guide instead covers
the architecture shared across them: what actually happens between
invoking a command and getting output on disk.

Two families, one plumbing
============================

All ``armoor-*`` console scripts (see the full list in ``pyproject.toml``'s
``[project.scripts]``) are thin wrappers: a ``get_parser_*`` function
builds an ``argparse.ArgumentParser`` (shared building blocks such as
``add_dask_parser_arguments``, ``add_logging_parser_arguments``,
``add_comp_io_parser_arguments``/``add_comp_parser_arguments`` live in
``armoor.cli.io``/``armoor.cli.log``), then a ``main_*`` function parses
``sys.argv`` and runs the actual work. Heavy imports (dask.distributed,
cartopy, scipy, xoa, ...) are deferred into these functions so that
``--help`` and shell completion stay fast even on a slow HPC filesystem.

- **Elementary executables** (:ref:`cliunit`) run a single task on an
  already-decoded input/output file pair, wrapped in
  ``armoor.cli.io.armoor_cli_session`` -- a context manager that sets up
  logging and a local Dask cluster around the call and tears it down
  afterwards. No metazone config is involved; strategies are either passed
  explicitly or auto-detected (:ref:`guide-colocation`'s "unit-level
  auto-detection" section).
- **Metazone-based executables** (:ref:`climeta`) run a whole pipeline,
  once per metazone, driven by the two config files described in
  :ref:`guide-configuration`.

The meta-pipeline stage model
================================

Every metazone-based executable follows the same shape -- open-decode
(:ref:`opendecode`) → filter → [colocate] → range/compute output → plot --
only the colocation stage and the on-disk layout differ between
``armoor-data`` (no reference dataset, so no colocation) and
``armoor-comp-*``/``armoor-bull`` (reference vs. product):

.. list-table::
   :header-rows: 1
   :widths: 30 35 35

   * - Stage
     - ``armoor-data``
     - ``armoor-comp-*``
   * - Filtered input
     - ``./data/metazones/{metazone}/{data.name}/``
     - ``./{comp}/metazones/{metazone}/{data.name}/``
   * - Colocated pair
     - *(n/a)*
     - ``./{comp}/coloc/{metazone}/{ref.name}/{prod.name}/``
   * - Computed output
     - ``./data/output/{metazone}/{data.name}/{otype}/``
     - ``./{comp}/output/{metazone}/{ref.name}/{data.name}/{otype}/``
   * - Plots
     - ``./data/plot/{metazone}/``
     - ``./{comp}/plot/{metazone}/{ref.name}/{otype}/``

``--only`` and ``--skip`` select the stages to run, which must be
consecutive (``comp`` stands for ``coloc,output``), e.g. to inspect
intermediate zarr files while you iterate on a config. Each run writes in
``--jsonfile`` what the next stage needs, given back with ``--from-load``,
``--from-coloc`` or ``--from-output``:

.. code-block:: bash

    armoor-comp-argo MZ comp.cfg 20 --only load,coloc --jsonfile coloc.json
    armoor-comp-argo MZ comp.cfg 20 --skip load,coloc --from-coloc coloc.json

``--datasets`` and ``--otypes`` restrict the datasets loaded and the output
types computed and plotted. The former options (``--filters-only``,
``--coloc-only``, ``--no-plot``, ``--plot-only``, ``--input-json``,
``--load-only``, ``--input-zarrs``, ``--dask-*``) are deprecated.

HPC dispatch
=============

``--hosts-cfg PATH`` (pointing at a *woom* ``hosts.cfg``) switches
``armoor-data``/``armoor-comp-*`` from running stages in the foreground to
submitting them as Slurm/PBS jobs, in waves (Wave 0: per-dataset load;
Wave 1: colocation and outputs per metazone; Wave 2: merge; Wave 3:
plotting per output type -- implemented in ``armoor.cli.hpc``), with
per-stage walltime/queue/cpu counts read from the ``[hpc]`` section of the
data/output ``.cfg``. Only the waves of the selected stages run: each job
runs its own stages with ``--only`` and reads the JSON of the previous wave
with ``--from-*``.

The odd ones out
==================

- ``armoor-bull`` generates bulletins (a fixed report format) rather than
  arbitrary plots/outputs; it shares the metazone/filter/colocation
  machinery but not the ``otype`` output model (:ref:`clibull`).
  ``armoor-diag`` is planned to follow the same shape but is not available
  yet.
- ``armoor-tick-*`` (``authentication``, ``authentication-info``,
  ``create``, ``description``, ``search``) talk to Shom's TICK
  (InfluxDB/Chronograf) stack for bulletin publication and have nothing to
  do with the filter/coloc/output pipeline at all (:ref:`tick`).

Discovering options
=====================

Every entry point supports ``-h``/``--help``; the generated reference for
each one (built from the same ``get_parser_*`` functions via
``sphinx-argparse``) lives under :ref:`cliunit` and :ref:`climeta`. Shell
completion is available via ``armoor-`` + Tab. When a command's behavior
depends on the current metazone/data config rather than on flags (which is
most of the interesting behavior for meta executables), see
:ref:`guide-metazones` and :ref:`guide-configuration` instead of the
``-h`` output.
