:command:`armoor-comp-alti`
===========================

Usage
-----

.. code-block:: bash

    armoor-comp-alti METAZONES CFGFILE [OPTIONS]

.. rubric:: Example

.. code-block:: bash

    armoor-comp-alti MANCHE,GASCOGNE comp_alti.cfg \
        --tbound 2025-06-01 2025-08-31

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

    --tbound 2025-01-01 2025-03-31

Scope
-----

Comparison with altimetry products (L4 product: ``fmt=cmems_alti_duacs``) on the
following variables:

- ``ssh``: sea surface height (ssh for the model, adt for the satellite).
- ``sla``: sea level anomaly, computed as the anomaly of ssh (for the model) or
  adt (for the satellite) over the colocated time steps within ``tbound``. This
  window is shorter than ``tbound`` if the data do not cover all of it.
- ``eke``: Eddy Kinetic Energy, from the geostrophic current anomalies derived
  from ``sla``.
- ``ke``: Kinetic Energy, from the total u and v.
- ``ke_geos``: Kinetic Energy, from the geostrophic u and v derived from ssh or
  adt.
- ``mke`` and ``mke_geos``: Mean Kinetic Energy, from the time-averaged total and
  geostrophic currents respectively.

``mke`` and ``mke_geos`` are computed from the current averaged over the same
window as ``sla`` (never split by ``trange_seq``/``tfreq``). They
carry a size-1 ``period`` dimension instead of ``time``, are saved in their own
``*_period_<start>_<end>.zarr`` colocation files, and are only produced by the
``maps`` and ``diagdisp_glob`` outputs.

Geostrophic energies are compared geostrophic against geostrophic, computed the
same way on both sides: geostrophic currents are derived with
``xoa.dyn.get_geos``, from the model ssh and from the DUACS adt (and from
``sla`` for ``eke``). The geostrophic currents provided by DUACS
(``ugos``/``vgos``/``ugosa``/``vgosa``) are ignored. ``ke`` and ``mke`` (total current)
are only compared when the reference provides a total current, which altimetry
does not: against DUACS they are dropped and only ``ssh``, ``sla``, ``eke``,
``ke_geos`` and ``mke_geos`` are compared.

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

    - ``cmems_alti_duacs``

metazone parameters
-------------------

    - ``tbound``
    - ``thours``
    - ``trange_seq``
    - ``tfreq``
    - ``polygon``
    - ``href``
    - ``oceanvars``
    - ``bathy``

    .. note::
       Other given parameters are ignored.

outputs
-------

    - ``diagdisp_glob``
    - ``diagdisp_sel``
    - ``timeseries``
    - ``maps``
    - ``spectrum``: isotropic wavenumber spectra of ``ssh`` and ``sla``,
      averaged over each time interval (``trange_seq``, or the whole
      ``tbound``), or of each time step (``tfreq``), and over the model
      points (members), with their slopes between 300 and 100 km and their
      variance at large scales (above 300 km), in the mesoscale (300 to
      100 km) and at small scales (below 100 km). The spectra are computed
      on the reference grid (``href``), from the gradients (prewhitening)
      and tapered along the coasts, see :mod:`xoa.spectral`.


.. argparse::
    :module: armoor.cli.main
    :func: get_parser_comp_alti
    :prog: armoor-comp-alti
    :nosubcommands:
