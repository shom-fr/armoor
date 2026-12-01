:command:`armoor-comp-clim`
===========================

Usage
-----

.. code-block:: bash

    armoor-comp-clim METAZONES CFGFILE [OPTIONS]

.. rubric:: Example

.. code-block:: bash

    armoor-comp-clim MANCHE,GASCOGNE comp_clim.cfg \
        --tbound 2023-01-01 2023-12-31

``METAZONES``
    Comma-separated list of metazone names to process (must exist in
    ``metazones.cfg`` or the file given to ``-m``).

``CFGFILE``
    Path to the comparison configuration file (see :ref:`clicomp`).

Time bounds (``--tbound``)
--------------------------

``--tbound`` overrides the ``tbound`` parameter defined in the metazone
configuration for the current run only.

.. code-block:: bash

    --tbound 2023-01-01 2023-12-31

The model outputs are grouped by calendar month over the full ``tbound``
period and averaged into monthly means (indices 1–12) before being compared
to the climatology.  If ``tbound`` spans multiple years, all same-month
values are averaged together.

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

    - ``woa18``
    - ``bobyclim``

    .. note::
       The reference dataset must carry ``ref=True`` in the ``[data]``
       section.  Its ``time`` coordinate is expected to contain monthly
       indices 1–12.

       ``bobyclim`` support is experimental and has not been validated on
       real files.  A ``UserWarning`` is emitted at runtime.

metazone parameters
-------------------

    - ``tbound``
    - ``polygon``
    - ``href``
    - ``vlevel``
    - ``oceanvars``

    .. note::
       Other given parameters are ignored.

outputs
-------

    - ``maps``
    - ``timeseries``


.. argparse::
    :module: armoor.cli.main
    :func: get_parser_comp_clim
    :prog: armoor-comp-clim
    :nosubcommands:
