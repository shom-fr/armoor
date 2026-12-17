:command:`armoor-comp-mooring`
==============================

Usage
-----

.. code-block:: bash

    armoor-comp-mooring METAZONES CFGFILE RADIUS [OPTIONS]

.. rubric:: Example

.. code-block:: bash

    armoor-comp-mooring GOLFE_DE_GASCOGNE comp_mooring.cfg 20.0 \
        --tbound 2025-01-01 2025-12-31

``METAZONES``
    Comma-separated list of metazone names to process (must exist in
    ``metazones.cfg`` or the file given to ``-m``).

``CFGFILE``
    Path to the comparison configuration file (see :ref:`clicomp`).

``RADIUS``
    Radius in kilometres of the disk used to spatially average model
    grid points around each mooring position.  Typical values: ``5.0``
    to ``50.0``.

Quality control (``--qc``)
--------------------------

Filter mooring observations by quality-control flag before colocating.

Syntax: ``<variable>:<min_flag>,<max_flag>``  *(dict format — colon
separates the variable name from the flag range)*

.. code-block:: bash

    --qc ptemp:1,2   # keep records where ptemp QC flag is 1 or 2

.. note::
   The mooring ``--qc`` uses a colon (``:``) between the variable name
   and the flag range, unlike ``armoor-comp-argo`` and
   ``armoor-comp-sst`` which use a comma throughout.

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

    - ``cmems_mooring``

metazone parameters
-------------------

    - ``tbound``
    - ``trange_seq``
    - ``tfreq``
    - ``tide``
    - ``tresample``
    - ``tsmooth``
    - ``polygon``
    - ``oceanvars``

    .. note::
       Other given parameters are ignored.

outputs
-------

    - ``timeseries``
    - ``spectrum``: frequency spectra of the time series at each depth and
      over each time interval (``trange_seq``, or the whole ``tbound``; not
      with ``tfreq``), averaged over the model points around the mooring
      (members), with the Welch method over segments of ``segment`` (the
      whole series by default, shortened to the interval), their slopes
      above 2.5 cycles per day and their variance in the subtidal (below
      0.8 cpd), diurnal (0.8 to 1.2 cpd), semidiurnal (1.7 to 2.2 cpd) and
      higher frequency bands. A model sampled daily has no energy above
      0.5 cpd, whatever the frequency of the colocation. An interval shorter
      than 1.25 days has no subtidal frequency, and one with a single sample
      has no spectrum.

.. argparse::
    :module: armoor.cli.main
    :func: get_parser_comp_mooring
    :prog: armoor-comp-mooring
    :nosubcommands:
