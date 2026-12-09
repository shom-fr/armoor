:command:`armoor-comp-argo`
===========================

Usage
-----

.. code-block:: bash

    armoor-comp-argo METAZONES CFGFILE RADIUS [OPTIONS]

.. rubric:: Example

.. code-block:: bash

    armoor-comp-argo MANCHE,PLATEAU comp_argo.cfg 50.0 \
        --tbound 2025-01-01 2025-12-31

``METAZONES``
    Comma-separated list of metazone names to process (must exist in
    ``metazones.cfg`` or the file given to ``-m``).

``CFGFILE``
    Path to the comparison configuration file (see :ref:`clicomp`).

``RADIUS``
    Radius in kilometres of the disk used to spatially average model
    grid points around each Argo observation.  Typical values: ``25.0``
    to ``100.0``.

Quality control (``--qc``)
--------------------------

Filter observations by quality-control flag before colocating.

Syntax: ``<variable>,<min_flag>,<max_flag>``

.. code-block:: bash

    --qc ptemp,1,2   # keep profiles where ptemp QC flag is 1 or 2

The variable name must match the armoor internal name (e.g. ``ptemp``,
``psal``).  Only observations within the closed interval
[``min_flag``, ``max_flag``] are kept.

Time bounds (``--tbound``)
--------------------------

``--tbound`` overrides the ``tbound`` parameter defined in the metazone
configuration for the current run only.

.. code-block:: bash

    --tbound 2025-01-01 2025-03-31

Pipeline control
----------------

By default all four pipeline stages run in sequence:
*load → coloc → output → plot*.
``--only`` or ``--skip`` select the stages to run (``comp`` stands for
``coloc,output``); they must be consecutive. A run that does not start at
*load* reads what the previous stage wrote in its ``--jsonfile``:

.. list-table::
   :header-rows: 1
   :widths: 45 55

   * - Example
     - Effect
   * - ``--only load``
     - Stop after loading and filtering.  Zarr files are written to
       ``{comp_name}/metazones/{metazone}/{data}/``.
   * - ``--only load,coloc``
     - Stop after colocation.  Zarr files are written to
       ``{comp_name}/coloc/{metazone}/{ref}/{data}/``.
   * - ``--skip plot``
     - Run load + coloc + output but skip the plot stage.
   * - ``--skip load --from-load load.json``
     - Reuse the loads of a previous run.
   * - ``--only output,plot --from-coloc coloc.json``
     - Recompute the outputs from the colocations of a previous run.
   * - ``--only plot --from-output outputs.json --otypes OTYPE``
     - Regenerate plots for a single output type from existing zarr files.

``--datasets KEY,...`` loads only some datasets of ``[data]`` and
``--otypes OTYPE,...`` computes and plots only some output types of
``[outputs]``. ``-j``/``--nworkers N`` sets the number of dask threads and
of plotting processes.

The former options ``--filters-only``, ``--coloc-only``, ``--no-plot``,
``--plot-only``, ``--input-json``, ``--load-only``, ``--input-zarrs`` and
``--dask-*`` are deprecated: they still work, with a warning.

HPC options
-----------

``--hosts-cfg PATH``
    Path to a *woom* ``hosts.cfg`` file.  When provided, armoor submits
    the selected stages as Slurm jobs (Wave 0 → Wave 3) instead of running
    them in the foreground.  Each job runs its own stages with ``--only``.
    With the load stage, the datasets of the ``load_<dataset>.json`` files
    given with ``--from-load`` (written by a previous HPC run) are not
    loaded again.

data formats
------------

    - ``cmems_argo``
    - ``cora_argo``

metazone parameters
-------------------

    - ``tbound``
    - ``trange_seq``
    - ``polygon``
    - ``vrange``
    - ``vlevel``
    - ``oceanvars``

    .. note::
       Other given parameters are ignored.

outputs
-------

    - ``diagdisp_glob``
    - ``diagdisp_sel``
    - ``taylor``
    - ``timeseries``
    - ``maps``
    - ``mvprofiles``
    - ``mdiagts``
    - ``uvprofiles``
    - ``udiagts``

.. argparse::
    :module: armoor.cli.main
    :func: get_parser_comp_argo
    :prog: armoor-comp-argo
    :nosubcommands:
