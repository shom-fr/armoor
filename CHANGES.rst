What's new
##########

Develop
=======

New features
------------

- Added a ``spectrum`` output to ``armoor-comp-alti`` and
  ``armoor-comp-mooring``: power spectral densities of the products and of
  the reference, their slopes and their variance in bands of scales, and
  their ratios (new ``armoor.comp.spectra.SpectralComp``). The spectra of
  the product members are averaged, rather than the spectrum of their
  average, which would lack the energy of their spread. The spectra are
  computed once the colocated files are combined (new ``spectra`` field of
  ``armoor.output_spec.OutputSpec``, the dimension of the spectra, and
  ``armoor.comp.comparison.Comparison.compute_spectra``), and plotted by
  ``armoor.comp.plot.PlotComp.spectrum``. The new ``segment`` output option
  sets the length of the Welch segments of the frequency spectra.
  There is one spectrum per time interval (``trange_seq``, or the whole
  ``tbound``) and per level (``vlevel``): the spectra of the levels of a
  vertical interval (``vrange``) are averaged. A time step (``tfreq``) has
  a wavenumber spectrum but no frequency spectrum, and an interval with a
  single sample is skipped with a warning.
- Added the ``wavenumber_spectrum`` and ``frequency_spectrum`` outputs to
  ``armoor-data``, for the ocean-model-shaped sources: the same spectra,
  slopes and band variances of a single dataset, without comparison,
  plotted by ``armoor.data.plot.PlotOceanModel``. The wavenumber spectra
  need a grid (no ``cloud`` nor ``section``). The ``segment`` output option
  is also available.
- Added ``armoor.spectra``, the spectral analysis of a dataset shared by
  ``armoor-data`` and ``armoor-comp-*``: ``Spectra``, with
  ``WavenumberSpectra`` for the isotropic wavenumber spectra of horizontal
  fields and ``FrequencySpectra`` for the frequency spectra of time series,
  computed with ``xoa.spectral``, and ``get_spectra`` to get the one of an
  output. Their figure is drawn by ``armoor.plot.plot_spectra``.
- Added a ``variables`` option to each ``[outputs]`` block of the
  ``armoor-comp-*`` configuration: only the figures of these variables are
  drawn (default: all of them). The tutorials use it, along with shorter
  periods, to draw only a few figures per output and keep the Read the Docs
  build within its time limit.
- Added ``armoor-comp-alti``: new comparison of model ``ssh`` outputs against
  altimetry products (``fmt=cmems_alti_duacs``), on ``ssh`` (adt for the
  satellite), ``sla``, Eddy Kinetic Energy from sla (``eke``), Kinetic Energy
  from u and v (``ke``), Kinetic Energy from u and v computed from ssh or adt
  (``ke_geos``), Mean Kinetic Energy computed from u/v and geostrophic u/v
  (``mke`` and ``mke_geos``)
  (new ``armoor.oceanvars.OceanVars.sel_eke``,
  ``armoor.oceanvars.OceanVars.sel_ke``, ``armoor.oceanvars.OceanVars.sel_ke_geos``,
  ``armoor.oceanvars.OceanVars.sel_mke``, ``armoor.oceanvars.OceanVars.sel_mke_geos``
  via the function ``get_geos`` from ``xoa.dyn``).
  sla is computed as the anomaly of ssh (for the model) or adt
  (for the satellite) over the colocated time steps within ``tbound``
  (``armoor.oceanvars.OceanVars.sel_sla``).
  ``mke``/``mke_geos`` are averaged over the same window
  (new size-1 ``period`` dimension, ``*_period_<start>_<end>.zarr`` coloc
  files) and only plotted by the ``maps`` and ``diagdisp_glob`` outputs.
  The geostrophic currents provided by DUACS are ignored: the reference
  ``ugos``/``vgos`` are recomputed from adt with ``get_geos``, like the model
  ones from ssh. ``ke``/``mke`` (total current) are only compared when the
  reference provides a total current, so not against DUACS.
- Added already-implemented ``armoor-comp-clim`` tool to CLIs.

- ``armoor-comp-*`` and ``armoor-data``: select the pipeline stages with
  ``--only`` or ``--skip`` among ``load``, ``coloc`` (comparisons only),
  ``output`` and ``plot`` (``comp`` stands for ``coloc,output``). A run that
  does not start at ``load`` reads the ``--jsonfile`` written by the previous
  stage, given with ``--from-load``, ``--from-coloc`` (new: the outputs can
  now be computed from saved colocations) or ``--from-output``.
  ``--datasets`` and ``--otypes`` restrict the datasets loaded and the output
  types computed and plotted, and ``-j/--nworkers`` sets the dask threads and
  plotting processes. With ``--hosts-cfg``, only the waves of the selected
  stages are submitted, and the ``load_<dataset>.json`` files given with
  ``--from-load`` are reused instead of loading these datasets again.

- ``[hpc] mem`` and ``mem_<stage>`` (``mem_load``, ``mem_comp``, ...) request
  the memory of the Slurm jobs (``#SBATCH --mem``); ``mem_<stage>`` takes
  precedence. They are ignored, with a warning, by the other schedulers.

- ``armoor.interp.regrid`` (and ``ds.interp.regrid*``) take a ``method``
  (``"bilinear"``, the default, ``"bicubic"`` or ``"conservative"``) and a
  ``weights_file``, where the weights are loaded from if already there and
  saved to otherwise. ``armoor-interp-horizontal`` exposes them with
  ``--regrid-method`` and ``--regrid-weights``.
- The comparisons compute the Pearson correlation (``corr``), next to the
  bias, rmse and centered rmse, with the samples that are valid in both
  datasets, and only where there are at least 3 of them: in the
  ``comp/corr`` group of the outputs, in the ``maps`` (between -1 and 1),
  with ``ds.stats.corr`` and in ``armoor-comp`` (``corr_*`` variables).
  The ``maps`` skip a statistic that is missing everywhere.
- New ``taylor`` output for ``comp_sst``, ``comp_argo`` and ``comp_models``:
  a Taylor diagram per variable with a point per product, made with xoa
  (``xoa.core.stats.taylor_stats`` and ``xoa.core.plot.plot_taylor``), the
  standard deviations being normalized by the one of the reference.

Breaking changes
----------------

- ``armoor-comp-*``: the ``mean`` and ``std`` of the product and of the
  reference only use the samples that are valid in both of them, like
  ``bias``, ``rmse``, ``rmsec`` and ``corr``. They change where only one of
  them has missing values.
- ``armoor-comp-models`` and ``armoor-data`` on model outputs (``hycom``,
  ``croco``, ``croco_xios``, ``cmems_model``, ``arpege_insta``): the
  statistics are weighted by the layer thickness and the horizontal cell
  size along the reduced dimensions (``Comparison.stats_weighted`` and
  ``DataType.stats_weighted``). The vertical is only weighted on the native
  levels of a model: not after a vertical regridding (``vlevel``,
  ``vfreq``), which ``armoor.interp.vinterp`` now marks with the ``vinterp``
  attribute; with ``vrange``, the dataset interpolated onto the levels of
  the other one keeps them weighted. Observations, gridded ones included
  (SST L4, WOA18, Bobyclim), are not weighted, and neither are points
  without a grid nor a dimension of one element.

- ``armoor-comp-*``: each output group is saved in a single
  ``<sort_key>/all.zarr`` holding one node per product, for every otype. The
  otypes that were not declared ``"output": "merge"`` (``maps``,
  ``diagdisp_glob``, ``diagdisp_sel``, ``mvprofiles``, ``mdiagts``,
  ``maps_current_drifter``, ``maps_trajectory_drifter``) used to write one
  ``<sort_key>/<product>.zarr`` per product instead. The plots already looped
  over the products of a store, so they are unchanged, but there is one plot
  task per group instead of one per product.

- ``armoor-data``: an output group that cannot be processed now fails the
  output stage with an ``ArmoorError`` naming the output, the group, the
  metazone and the product. It used to be logged and skipped, which only left
  a figure missing and let the run, and the integration tests, succeed.

- Argo: the ``X_ADJUSTED`` variables are now always preferred to the raw
  ones where defined (QC following the same choice). ``temp`` used to come
  from the raw ``TEMP``, and ``pres`` from ``PRES`` or ``PRES_ADJUSTED``
  depending on the Python hash seed, so that the same files gave a different
  number of profiles from one run to the next.

- After a radius horizontal colocation, the ``member`` dimension is now the
  rank among the points matched at each time, instead of the union of the
  points matched at any time (almost all NaN for Argo).

- The ``timeseries`` outputs now store the member-averaged product in
  ``prod/data``.

- The CROCO decoded depth, the pressure computed from depth and the outputs
  of the gsw functions (``ptemp``, ``pdens``, ``sndspeed``, ...) are now
  float32 (below 1 mm on depth and 1e-3 dbar on pressure).

- When a run stops before plotting (``--skip plot``, former
  ``--filters-only``/``--coloc-only``), the NetCDF files are only written
  when ``netcdf`` is in ``[outputs] fmt``, and listed in
  ``<jsonfile>.netcdf.json``; ``--jsonfile`` holds the zarr paths for the
  next stage.

- The horizontal regridding is made by ``xoa.regrid.Regridder`` instead of
  xESMF, so ``xesmf``, ``esmf`` and ``esmpy`` are no longer dependencies.
  Since no xoa release has it yet, xoa is installed with pip from its
  develop branch on GitHub, like woom and shoot, instead of conda-forge,
  and xoa's own dependencies (``netcdf4``, ``platformdirs``, ``pooch``)
  are added to the conda environment. The results differ from xESMF
  by about 1e-5 relative, since the bilinear interpolation is made in
  longitude/latitude instead of on the sphere, and the masked points are the
  same, except the destination points that lie exactly on the edge of the
  source grid, which xoa interpolates while ESMF left them missing.
  The time of the destination grid is still ignored, the regridded data
  stay lazy with dask and keep their floating point type, like with xESMF.

Deprecations
------------

- ``--filters-only``, ``--coloc-only``, ``--no-plot``, ``--plot-only``,
  ``--input-json``, ``--load-only``, ``--input-zarrs`` and ``--dask-nworkers``
  of ``armoor-comp-*`` and ``armoor-data`` are deprecated in favour of
  ``--only``/``--skip``, ``--from-*`` and ``-j/--nworkers``. They still work,
  hidden from the help, with a warning. ``--dask-processes``,
  ``--dask-memorylimit``, ``--dask-dashboardaddress`` and
  ``--dask-localdirectory`` are ignored.

Performance
-----------

- Coloc: the product grid points never within the radius of a
  time-dependent reference are dropped before the time interpolation (peak
  memory of ~240 GB on an 80-level CROCO for comp_argo). The colocated
  datasets are computed once before being split into ranges, instead of once
  per written file, and the colocation files are written by 8 threads.

- Outputs: the stores are written in parallel (at most 8 writes in flight),
  the datatree metadata is consolidated only once, and the output types
  holding the same data (``mvprofiles``/``mdiagts``/``diagdisp_sel``,
  ``uvprofiles``/``udiagts``) are computed and written once, the others being
  relative symbolic links. The coloc files are opened without the xarray
  cache, so that the member-resolved product is no longer held in memory.

- Load: the variables no metazone keeps are not staged, the staging goes to
  ``$TMPDIR`` instead of ``/dev/shm`` when it does not fit in half of the
  Slurm job memory, and the load outputs are chunked according to the way
  the comparison reads them (new ``armoor.chunks`` module, ``chunk_type`` of
  the comparison and data type classes).

- CROCO and HYCOM files are read by whole time steps
  (``armoor.chunks.read_chunks``), CMEMS and Sloop model files are combined
  without being loaded, and the pressure is computed lazily.

- Argo: the shallow-profile filter is vectorized and the files are decoded
  in parallel above 50 files (~200 s -> ~18 s for 598 monthly files).

Bug fixes
---------

- ``armoor-comp-drifter`` crashed when ``FREQ`` was not the time step of the
  drifter data (hourly). The drifter positions are now averaged over periods
  of ``FREQ``, centered on the times of the simulation, and the integration
  step (one hour) is shortened when it does not divide ``FREQ``.

- The times of the data averaged by ``tresample`` (metazones) or
  ``armoor-filters-time --resample`` are now the centers of the periods, not
  their start. Below one day, the periods are centered on the multiples of
  the frequency; daily and monthly means keep the calendar periods. Nothing
  is done when the time step of the data is longer than the frequency,
  instead of adding empty times: ``armoor-comp-drifter`` had most of its
  model currents empty with ``tresample=3h`` and a daily model.

- The ``armoor-*`` commands failed on their first numba compilation (e.g.
  numbagg, through xarray's ``nanmean``) with "Cannot set NUMBA_NUM_THREADS
  to a different value once the threads have been launched": they limited
  OpenMP/BLAS/numba to one thread in ``armoor.cli.main``, after the
  ``armoor`` package had imported numba and launched its threads (importing
  ``xoa.sigma`` does). The limits are now set by the package itself, before
  any import, for the ``armoor-*`` commands only (``armoor.CLI_THREAD_LIMITS``).

- ``mapseries``: a source without depth (satellite SST, a model's 2D
  SST/SSS) now gets the "clim" row of a depth-resolved climatology (e.g.
  WOA18 with ``vlevel``), from its shallowest level. It was missing, with
  the warning ``clim='woa18' configured but not resolved``.

- ``mvprofiles``: the time steps and levels empty in ref or prod are dropped
  from both, which failed with ``IndexError: index ... is out of bounds``.

- HYCOM: ``u`` and ``v`` are now shifted onto the T-grid across the dask
  chunk borders (e.g. column 1023 of ``u`` was wrong on the med grid).

- Pressure: depths more than 5 m above the surface (e.g. CROCO land points)
  give NaN with a warning instead of an error.

- Load: the prefilter of trajectories and profiles combines the lat and lon
  selections, the lon one overwrote the lat one.

- HPC: the staging uses a private directory (a ``PermissionError`` occurred
  when another user had left one on the node), cancelled Slurm sibling jobs
  are really stopped with ``scancel`` and clean their staging directory, and
  ``ncpus_comp``, ``ncpus_output`` and ``ncpus_plot`` are read as integers.

- ``open_decode_croco`` and ``open_decode_croco_xios`` accept the ``z_rho``
  and ``z_w`` heights of the sigma levels, which is how xoa names them since
  its develop branch, instead of ``depth_rho`` and ``depth_w``.

- ``open_decode_hycom`` integrates the layer thicknesses chunk by chunk:
  ``xoa.grid.dz2depth`` loads dask arrays in memory since xoa's develop
  branch, so the depth was no longer lazy and the final rechunk failed.

- The ``depth`` of the ``generic`` specs of ``cf.cfg`` is ``positive=down``,
  like in ``cf_generic.cfg`` and xoa. Both files keep ``z`` as an alternate
  name of ``level``, unlike xoa, since it is armoor's vertical dimension.

- The potential and in situ temperatures and the sound speed computed by
  ``ds.oceanvars`` convert the practical salinity to absolute salinity, as
  TEOS-10 expects, instead of using it as an absolute salinity: the
  temperatures change by up to about 1e-3 °C and the sound speed by about
  0.01 m/s. The conversions are made by ``xoa.thermdyn``.

- The ``polygon`` filter selects the points with ``xoa.core.mask.polygon_mask``
  instead of ``matplotlib.path``, which fixes the polygons that cross the
  dateline. The points that are exactly on the edges of a polygon may be
  selected differently: for a rectangle, they are now those of the southern
  and western edges, instead of the southern and eastern ones.

- Viewer: the point, time series and section endpoints take the nearest grid
  point in great circle distance (``xoa.core.geo.SphericalKDTree``), instead
  of a distance in degrees of latitude and longitude, which favoured the
  points along the meridians far from the equator and ignored the dateline.
  The grid points with a NaN longitude or latitude are ignored. The distances
  along a section come from ``xoa.geo.haversine``.

Refactoring
-----------

- The datasets of an output group are combined by a single function,
  ``armoor.combine.combine``, for both ``armoor-comp-*`` and ``armoor-data``,
  which had their own implementations. ``armoor-data`` thus gets the handling
  of the whole-window averages and of the variables of different dimensions
  of ``armoor-comp-*``, and its list of ``vrange`` attributes has no
  duplicates. In both, the ``trange`` attribute spans all the time steps only
  when the datasets come from several time ranges; it is kept otherwise.

- The eddy diagnostics of ``armoor-data`` outputs (``vmax_radius``, and the
  pdfs of ``pdf_eddies``) are computed by ``DataEddies.compute_diags``, a
  ``DataType`` hook that does nothing for the other data types, instead of
  being attempted on every dataset by the generic output pipeline.

- The ``eddy_type`` of the eddy detections is stored as ``int8`` with the CF
  attributes ``flag_values`` (-1, 1) and ``flag_meanings``
  (``cyclone anticyclone``), whatever the tracker: it was a float for
  py-eddy-tracker and an integer for sacso and shoot.

- The output types of ``armoor-comp-*`` and ``armoor-data`` are declared
  with ``armoor.output_spec.OutputSpec`` instead of dictionaries:
  ``outputs_params`` maps each otype to an ``OutputSpec(split_by=...,
  concat_along=..., stats_over=..., include_period=..., requires=...,
  conflicts=...)``. The former ``sort``, ``concat``, ``stat``, ``period``,
  ``mparams_pro`` and ``mparams_con`` keys are renamed after what they do. A
  misspelled parameter or an unsupported dimension raises an error at import,
  and a ``Comparison`` or ``DataType`` subclass still declaring a dictionary is
  refused when it is defined. The otypes handled by hard-coded lists now
  declare it: ``per_profile`` (``uvprofiles``, ``udiagts``),
  ``keep_unmerged`` (the same and ``sections``), ``member_mean_only``
  (``timeseries``). ``comp_drifter`` no longer declares its parcels
  preprocessing as a fake ``"preproc"`` output: ``Comparison.preproc`` is
  called for every comparison and does nothing by default.

- ``armoor.interp.grid2loc`` (and so ``grid2section``, the ``cloud`` colocation
  and ``armoor-interp-horizontal --cloud/--section``) interpolates with
  ``xoa.interp.Interpolator`` instead of ``xoa.regrid.grid2loc``, chunk by chunk:
  the result stays lazy with dask, so the memory no longer grows with the size
  of the files, and the values are the same. The vertical dimension may have
  any name, a depth on the horizontal grid is interpolated even when it does
  not depend on time, and the coordinates that are not horizontal are kept.

- ``grid2track`` and ``armoor.diags.parcels`` import ``grid2loc`` from
  ``xoa.interp``, where it is defined, instead of ``xoa.regrid``.

- The divergence, relative vorticity and Okubo-Weiss parameter of
  ``ds.oceanvars`` are computed by ``xoa.dyn`` instead of ``shoot.dyn``, with
  the same values, so ``shoot`` and its ``argopy`` pin are no longer
  dependencies. The ``eddy_shoot`` format is still read. The geostrophic
  currents behind ``ke_geos``, ``mke_geos`` and ``eke`` (``armoor-comp-alti``)
  come from ``xoa.dyn.get_geos`` too.

- The gaussian kernel of the ``tsmooth`` filter comes from
  ``xoa.filter.get_window_func``, with the same values.

- ``armoor.stats.rms`` and ``armoor.stats.crms`` (and so ``ds.stats.rmse``,
  ``ds.stats.rmsec`` and the ``rmse`` and ``rmsec`` of the comparisons) are
  computed by ``xoa.stats.rms``, with the same values and variable names.

v2026.10.0
==========

New features
------------

- Added ``wmo_platform_code`` and ``institution_country`` (if exist) 
  in ``open_decode_cmems_insitu``.
  
- Added ``armoor-comp-hydrosection``: new comparison tool for 3D model
  outputs against observed hydrological sections. Covers gliders
  (``fmt=cmems_insitu, platform=glider``) -- a single glider mission file
  already holds several profiles at their own (time, lon, lat), i.e. a whole
  section -- and ODAR-processed towed-CTD sections (``fmt=odar``: seasoar
  today, scanfish/rapidcast/MVP need no new code, just their own bundled
  sample to confirm against -- see the new ``OdarDecoder``/
  ``open_decode_odar``, dispatched purely by each file's own
  ``ODAR_DATASET_TYPE`` attr, no ``platform=`` needed). ODAR sections carry
  raw conductivity instead of salinity, so ``armoor.oceanvars``'
  ``sel_sal`` now falls back to ``gsw.SP_from_C`` (conductivity in mS/cm,
  the unit ODAR already reports, no conversion needed) when ``sal`` is
  absent -- and ``sel_ptemp`` was fixed to call ``sel_sal()`` instead of
  checking ``"sal" in ds`` directly, a latent ordering bug only exposed by a
  derived (not raw) salinity: ``comp_vars`` lists ``"ptemp"`` before
  ``"sal"``, so potential temperature was being computed before the lazily
  derived salinity had been materialized.
  Colocation always: time-matches nearest-to-reference, interpolates the
  product onto the reference's own moving track (new
  ``HorizontalColocation.track`` / ``armoor.interp.grid2track``, a
  pointwise (time, lon, lat)-paired interpolation -- unlike ``cloud``'s fixed
  station list, whose "time" x "npts" cross product a moving track can't
  use), and vinterps the product onto the reference's own per-profile depth
  levels (forced ``vrange`` vertical colocation, like
  ``CompMooring``/``CompDrifter``'s depth-based forcing). Comparison
  variables: ``ptemp``, ``sal``, plus derived ``pdens``, ``temp``,
  ``sndspeed``, ``mld``. Output: ``sections``, one PNG per variable --
  distance-vs-depth ref/product/diff panels for depth-resolved variables,
  ref/product/diff line curves for 2D variables (e.g. mld).

  Also computes the geostrophic current normal to the section (new
  ``armoor.oceanvars.OceanVars.sel_cgeo``, via
  ``gsw.geo_strf_dyn_height``/``gsw.geostrophic_velocity``), independently
  for the reference and the product from their own colocated hydrography --
  not derived from any model current field, so both sides are computed the
  same way. Unlike every other comparison variable, this collapses N
  stations into N-1 station-pair values (one per pair of consecutive
  profiles, oriented perpendicular to the line joining them by
  construction), so it lands on its own new ``"pair"`` dim -- automatically
  picked up as a third dims-signature group in the existing ``sections``
  output/plot machinery (``armoor.comp.plot.PlotComp._sections_2d``/
  ``_sections_distance`` now take a ``dim=`` argument for this). The
  reference pressure for the dynamic-height calculation (the depth assumed
  to have zero velocity) is set via the new ``armoor-comp-hydrosection
  --cgeo-ref DBAR`` CLI option (default: 0 dbar, i.e. referenced to the
  sea surface) -- a per-run option, not a metazone.cfg field, per the CCTP.

  Added the ``woom`` integration test (``test_comps_woom.py::test_comp
  [comp_hydrosection]``), covered by a new bundled sample
  ``_samples/GL_PR_GL_9999999_20260620.nc``: the real profile shapes
  (depth/temp/psal) from ``GL_PR_GL_8901067_20240816.nc`` (a genuine glider
  mission, North Sea, 2024-08-16), repositioned in space/time to fall inside
  the woom test suite's shared region/time window -- no real glider mission
  currently overlaps that window (checked against the CMEMS in-situ TAC
  index). The file is clearly flagged as synthetic in its own attrs
  (``platform_code=9999999``, a ``comment`` explaining the repositioning);
  temperature/salinity values are not physically representative of the
  substitute location/date.

  Added a real, unmodified seasoar sample, ``_samples/seasoar.nc`` (Bay of
  Biscay, 2026-07-12, 28 profiles), used by ``open_decode_odar``'s unit
  tests and a second ``comp_hydrosection`` end-to-end test exercising the
  conductivity-to-salinity path against real sensor data.

- Added a ``mapseries`` otype to ``armoor-data``: renders one map per native
  time step (instead of a single aggregated map), with the color scale fixed
  once over the whole series, current/wind vectors overlaid via quiver or
  barbs, and an optional climatology min/max reference row. New ``[outputs]``
  options: ``nstd``, ``vector_style``, ``vector_scale``, ``rarification``,
  ``barbs_length``, ``barbs_linewidth``, ``quiver_scale``, ``clim`` and
  ``cbar_group``. ``armoor-data`` also now accepts ``woa18``, ``bobyclim``,
  ``cmems_sst_l4``, ``cmems_sst_l3``, ``cersat_sst_l3`` and ``arpege_insta``
  input formats.

- Added a ``vsections`` otype to ``armoor-data``: extracts and plots vertical
  sections (distance vs depth) along a broken-line transect, using the same
  geodesic, multi-segment interpolation as ``armoor-interp-horizontal
  --section``. Metazones now accept a ``[[section]]`` subsection, mutually
  exclusive with ``cloud``, with a shared ``dx`` and one or more named
  ``[[[transect_name]]]`` subsections (each with its own ``coords``) to
  extract several sections from the same metazone.

- Re-added ``armoor-tick`` (dropped during the ``cli/main.py`` refactor):
  ``armoor-tick-create``/``search``/``description``/``authentication``/
  ``authentication-info`` manage GitLab issues used to report and track
  anomalies, ported onto the current ``get_parser_X``/``main_X`` CLI pattern.

- Added HPC job submission support to ``armoor-data`` (``--hosts-cfg``),
  mirroring ``armoor-comp-*``'s wave-based Slurm/PBS pipeline but without a
  colocation wave. New ``data.ini`` ``[hpc]`` section.

- Registered ``t2m``, ``si10``, ``r2`` and ``prmsl`` in
  ``armoor.CMAP_VARS``/``MINMAX_VARS`` for sensible default colormap
  and min/max scaling in plots.

- Added ``bathy`` and ``ssh`` ocean variables
  (``OceanVars.sel_bathy``/``sel_ssh``).

- Added three ``armoor-data`` eddy-detection plot types: ``map_eddies``
  (eddy contours per timestep), ``map_occurence_eddies`` (detection
  occurrence over a grid box) and ``histogram_eddies``.

- Exposed ``pres`` (pressure) as a selectable ``oceanvars`` variable
  (``OceanVars.sel_pres``), previously internal-only.
  ``armoor-filters-oceanvars --help`` now lists all available varnames.

- ``armoor-bull``: added an optional ``[ocean-features]`` section describing
  the main ocean features of each zone (upwelling, river plume, fronts,
  internal waves, ...), rendered as a collapsible block per zone after the
  descriptions, with a configurable ``title`` (default: "Main ocean
  features").

- ``armoor-bull``: comparison types, zones, sections, outputs and image
  zones now accept an optional ``label`` used for display instead of the
  raw config key. The header accepts an optional ``logo`` path (png, jpg,
  svg, gif), and ``[summary]`` declares a ``period`` entry (overridden by
  ``--period``). Empty summary entries are no longer shown.

- ``open_decode_croco(..., fmt="croco_xios")`` decodes the XIOS outputs of
  CROCO with the new ``open_decode_croco_xios``, instead of decoding them as
  native outputs, which failed on the XIOS dimension names. The files of an
  output are concatenated in time and the outputs merged (same points, same
  times); the domain dimensions (``x``/``y``, ``x_<domain>``/``y_<domain>``)
  are located at the rho, u or v points, including the extraction domains
  of sloop (``<zone>_T``, ``<zone>_U``, ``<zone>_V``) whose u and v points
  are the faces of their rho cells. The velocities (``u``/``v``,
  ``u_surf``/``v_surf``) are averaged on the rho points (NaN where a face
  is missing at a boundary of the grid) and rotated with ``angle``; the
  rho points of outputs on the u and v points only are rebuilt from the
  faces. ``h``, ``angle`` and ``mask_rho``, when not written by XIOS, are
  taken from a CROCO grid file given with the outputs, located with the
  coordinates. The depth of the levels is computed with the s-coordinates
  of xoa (``ocean_s_coordinate_g2`` with ``Vtransform = 2``, else
  ``ocean_s_coordinate_g1``, as ``set_depth.F``) from ``h``, ``zeta``, the
  ``s_rho`` axis, ``Cs_rho`` and ``hc``, ``Vtransform``, ``theta_s`` and
  ``theta_b`` written as fields by XIOS or as global attributes
  (``VertCoordType``); ``Cs_rho`` is computed with the stretching curves of
  CROCO, not available in xoa, if absent. The decoded dataset has the same variables and
  dimensions as with the native outputs.

- ``armoor.interp.vinterp`` accepts ``extrap``, the extrapolation mode of
  ``xoa.regrid.regrid1d`` (default ``"both"``): ``"bottom"`` extrapolates a
  positive depth toward the surface only, without values below the deepest
  level of each column.

- ``ArmoorFilters.tidal_filter`` accepts ``errors="raise"`` to raise the
  error of a variable that cannot be filtered (data less than hourly
  sampled...), instead of logging a warning and keeping it unfiltered
  (``errors="warn"``, default).

Breaking changes
----------------

- ``armoor-bull``: ``[images]`` now expects a
  type / section / output / zone / ``path`` layout, with a new *section*
  level (e.g. ``sst_l4``, ``argo``) between the comparison type and the
  output. Configs using the old type / output / zone layout now raise an
  explicit ``ValueError`` instead of silently producing a bulletin without
  any picture: add a section level to your bull config (see
  ``doc/examples/configs/bull.cfg``).

- ``armoor-bull`` no longer ships the Shom logo nor shows it by default: set
  ``[header] logo`` to display one. The default title is now the neutral
  "Ocean Forecast Qualification Bulletin".

- Relicensed armoor from Shom's internal proprietary terms ("cannot be
  used and distributed without permission") to the Apache License 2.0,
  matching ``xoa``. Anyone redistributing or depending on armoor should
  review the new ``LICENSE.rst``.

- Moved every ``armoor.base.*`` submodule (``dispatch``, ``filters``,
  ``interp``, ``io``, ``misc``, ``oceanvars``, ``plot``, ``ranges``,
  ``stats``) up to the top level (e.g. ``armoor.base.io`` ->
  ``armoor.io``), merging ``base/__init__.py``'s ``LINE_COLORS``/
  ``CMAP_VARS``/``MINMAX_VARS`` into ``armoor/__init__.py``. Update any
  ``armoor.base.X`` import. ``armoor/tests/`` also moved to a top-level
  ``tests/`` directory.

- ``armoor-bull``: Jinja2 autoescape is now enabled on the HTML template,
  so raw HTML in config descriptions (zones, sections, ``[ocean-features]``,
  ...) is rendered as plain text.

Deprecations
------------

Refactoring
-----------

- ``armoor.interp.grid2loc`` now interpolates variables in parallel
  (one thread each, capped at ``--dask-nworkers``) instead of serially,
  since xoa's interpolation core runs single-threaded on already-
  materialized numpy.

- ``armoor.data.output.OutputProcessor`` similarly parallelizes saving
  interpolated datasets and processing sorted output groups, previously
  done one at a time.

- Added NumPy-style docstrings to every public function/method that had
  none, and PEP 484 type hints to ``armoor.cli``, ``data.interp``,
  ``data.output``, ``diags.eddies`` and ``tick.ticket``. Translated
  remaining French text (code, docstrings, log messages,
  ``doc/tick.rst``'s issue-field table) to English, and removed dead/
  commented-out code (~590 unused lines in ``armoor/comp/io.py`` alone).

- Replaced the legacy ``[tool.black]``/``[tool.flake8]`` configuration with
  an equivalent ``[tool.ruff]`` one (line-length 100, quote-style preserve)
  and applied ruff (lint + format) and bandit to the whole ``armoor/``
  package through pre-commit.

Bug fixes
---------

- Fixed several ``armoor-comp-*`` pipeline bugs found while building the
  tutorials: the zarr-write progress bar's 30s refresh interval stalled
  every write by up to that long regardless of data size (dropped to
  1s); reference/product file classification matched ``"ref"`` as a bare
  substring anywhere in the path, so a metazone named e.g.
  ``modelzone_href`` misclassified every product as a second reference
  and silently paired the wrong dates together; ``vrange`` attrs were
  appended once per concatenated time slice instead of de-duplicated,
  blowing up output filenames (``File name too long``) on metazones
  spanning enough slices; ``_mvprofiles`` hardcoded the per-location axis
  name as ``member``, breaking cloud-based colocation (named ``npts``
  instead), and ``uvprofiles``' ``_safe_reduce`` crashed when no
  ``member`` dimension was present at all; and ``StatsComp`` didn't
  recognize ``armoor-comp-clim``'s forced ``tmonth`` matching as a reason
  to reduce the ``time`` dimension, leaving ``otype=maps`` with an
  unreduced multi-month dimension that crashed ``pcolormesh``.

- Fixed ``armoor-data`` output dispatch using the user-chosen ``[outputs]``
  section name instead of ``otype`` to select the plot method, which made
  plotting fail (e.g. ``Data plot 'vsection' not found``) unless a section
  happened to be named exactly like its ``otype``.

- Fixed ``armoor.bull`` missing from ``pyproject.toml``'s packaged modules
  list, so it wasn't actually shipped in the installed package.

- Fixed ``update_auth_cfg`` (``armoor-tick-authentication``) writing empty
  nested sections (e.g. ``proxies``) as a bare string, which made the
  resulting ``auth.cfg`` fail re-validation on the very next run.

- Fixed two intermittent deadlocks in the ``woom`` integration test suite
  (``test_armoor_woom.py``), both caused by contention on xarray's netCDF4
  write lock. ``save_output``/``zarrs2netcdfs`` now use the ``synchronous``
  dask scheduler for netCDF I/O, and ``armoor_cli_session`` re-asserts the
  local scheduler for the whole command. Also adds a test watchdog thread
  so a stuck job can't hang the suite forever.

- Fixed ``armoor-data`` on terrain-following (sigma) models such as CROCO
  when a metazone configures neither ``vlevel`` nor ``vrange``: the native
  vertical-level fallback labelled every level after the first grid point
  (``nan`` on land), so all levels were written concurrently to the same
  ``prod_nan.zarr`` and failed with ``FileNotFoundError: '0.0'``. The
  fallback no longer splits formats whose native levels are not at fixed
  depths (new ``Decoder.fixed_levels`` class attribute, ``False`` for
  ``croco`` and ``hycom``, copied into ``ds.attrs["fixed_levels"]`` at
  load time), ``ranges.vlevels`` labels levels with the first finite value, and saving
  now fails early with a clear error if two datasets share a file name.

- ``mdiagts`` now accepts ``vrange`` (like ``mvprofiles``); only ``vlevel``
  is still rejected. ``armoor-data`` also no longer reports "No output
  sub-section defined" when sub-sections exist but were all rejected.

- ``armoor-bull``: renamed ``[meta-zones]`` to ``[zones]`` in ``bull.ini``
  to match the section actually read by ``Bull``, so zones are now
  validated and their ``label`` is used.

- ``armoor-bull``: collapsed zone blocks (ocean features and image
  galleries) are now shown in the PDF output, since WeasyPrint runs no
  JavaScript. Globbed image paths are now sorted, missing images/logo are
  logged as warnings, and the image modal no longer relies on the
  deprecated global ``event``.

- ``open_decode`` sets the CF attributes of the decoded datasets of every
  format with the generic CF specs (``cf_generic.cfg``) through the new
  ``format_cf``: the attributes of the variables known by name or alternate
  name are the first values of their specs, except the standard names
  relative to the grid (velocities not rotated), and the bookkeeping
  attributes of the models (``online_operation``, ``interval_write``...)
  are removed. ``cf_generic.cfg``: ``degree_celsius``,
  ``sea_surface_height_above_geoid``, ``sea_water_sigma_theta``,
  ``ocean_mixed_layer_thickness``, ``sea_water_pressure``, ``depth``
  positive down, ``sea_binary_mask`` (mask of CROCO), eastward and
  northward velocities first, and alternate names of the ``OceanVars``
  names (``sndspeed``, ``cspeed``, ``u_surf``, ``v_surf``).

- ``open_decode`` accepts a list of paths or patterns.

- ``OceanVars``: the computed variables (``pdens``, ``sndspeed``, ``mld``,
  ``temp``, ``pres``, ``cspeed``) have the CF attributes of the generic CF
  specs (``reference_pressure`` for ``pdens``), and ``cdir`` its own (radian,
  counterclockwise from east), instead of those of an input (``pdens`` was a
  "Salinity", ``pres`` a "Depth"...).

- ``armoor.interp.regrid`` regrids the coordinates on the ``x`` and ``y``
  dimensions other than ``lon`` and ``lat`` (``depth`` of the sigma
  levels...), which were removed.

- ``ArmoorFilters.tsmooth`` failed on a dataset without ``depth``
  (``KeyError``).

- ``ArmoorFilters.tidal_filter`` and ``ArmoorFilters.tresample`` filter the
  coordinates that depend on time (``depth`` of the sigma levels...) with
  the variables: ``tidal_filter`` left them unfiltered and ``tresample``
  removed them.

- ``open_decode_croco``: the velocities rotated to east and north have the
  standard names ``eastward_sea_water_velocity`` and
  ``northward_sea_water_velocity`` instead of those of the grid axes
  (``sea_water_x_velocity``...), and the depth of the levels the attributes
  of a positive depth (``standard_name = "depth"``, ``positive = "down"``)
  instead of those of the height computed by xoa.

- Capped ``argopy`` below 1.5. This unused transitive dependency of
  ``shoot`` is installed by pip on top of the conda environment: argopy 1.5
  lifts its cap on ``xarray``, whose newest version calls
  ``zarr.open_group(zarr_format=...)``, rejected by the pinned zarr 2.18.
  This broke every ``to_zarr()`` call (tests, CLI tutorials, doc build).

Documentation
-------------

- Fixed remaining Sphinx build warnings and added missing modules to
  ``doc/api.rst``. Documented the ``[outputs]`` section of
  ``armoor-comp-*``/``armoor-data`` config files.

- Added an in-depth "guides" section (colocation, metazones,
  configuration, executables) for concepts that cut across several
  ``armoor-comp-*`` executables and don't fit the per-command reference
  pages, cross-linked from the existing reference/``howtostart`` pages.

- Migrated the tutorials from hand-written Jupyter notebooks (executed by
  ``nbsphinx``, now dropped from the ``doc`` extra along with
  ``ipykernel``) to plain Python scripts at the repository root
  (``tutorials/``), executed and rendered as a gallery by
  ``sphinx-gallery`` at doc-build time -- every page gets a thumbnail
  from one of its own generated figures, plus downloadable
  ``.py``/``.ipynb``/``.zip`` versions. They're split into two
  subsections: a library walkthrough (the Python API/accessors, no CLI
  involved) and command-line tool tutorials (``armoor-data``,
  ``armoor-comp-*``) -- the latter now ship their real
  ``data.cfg``/``metazones.cfg`` files next to the script and display
  them with ``literalinclude`` (same convention as the configuration
  examples gallery), rather than building them from an embedded string.

- Documentation and project metadata now point at GitHub as well as
  GitLab: ``README.rst``, ``doc/conf.py``, ``doc/contributing.rst``,
  ``doc/index.rst``, ``doc/install.rst`` and ``pyproject.toml`` link to
  ``github.com/shom-fr/armoor``, and the repo gained GitHub-native
  project files (``.github/ISSUE_TEMPLATE.md``,
  ``PULL_REQUEST_TEMPLATE.md``, ``dependabot.yml``, and a
  ``workflows/ci.yml`` translating the GitLab CI pipeline's lint/test/doc
  stages), matching the ``shom-fr/xoa``/``shom-fr/woom`` convention.

- Added a Read the Docs configuration (``.readthedocs.yaml``, with an
  editable install so the tutorials find ``armoor/_samples``) and collapsed
  the sidebar navigation to keep the HTML build under the Read the Docs
  timeout.

- New ARMOOR logo (two interlaced O's comparing observations with a
  model), drawn with matplotlib at doc-build time by
  ``doc/_logo/armoor_logo.py`` (header logo in light and dark, favicon, and
  a new "Logo" appendix page). Lettering is Manrope Bold, shipped with its
  SIL OFL licence.

- Added a GitHub Actions host to the woom integration test configuration
  (``tests/integration/woom/hosts.cfg``).

2026.7.0
========

New features
------------

- Added ``armoor-comp-clim``: new comparison tool for 3D model outputs against
  an observed hydrological climatology (WOA18 or Bobyclim) for ``ptemp`` and
  ``sal``.  Colocation uses a new monthly grouping method
  (``TimeColocation.tmonth``) that averages model outputs by calendar month
  before comparing them to the climatology month by month.  Outputs: ``maps``
  and ``timeseries``.

- Added ``armoor.viewer`` subpackage: an interactive web viewer for armoor/xarray
  ocean datasets.  It provides a Flask application
  with 10 REST API blueprints (datasets, tiles, wind, section, timeseries, …),
  an iTowns 3D globe with an offline Blue Marble basemap, and a particle
  animation system for current visualization.  Run with ``armoor-viewer`` after
  installing ``flask``, ``flask-cors``, and ``pillow``.

- ``armoor-viewer`` now supports a 2D render mode (Leaflet planisphere) as an
  alternative to the 3D iTowns globe, for machines without WebGL2 support
  (e.g. headless HPC login nodes with software-only OpenGL).  The mode is
  auto-detected client-side by default, can be forced with
  ``armoor-viewer --render-mode {auto,2d,3d}`` or
  ``$ARMOOR_VIEWER_RENDER_MODE``, and can be switched at runtime from the
  sidebar toggle.

- Added mixed layer depth (MLD) as a computable ocean variable.

- Added horizontal coarsening support.

- Added the ``sloop`` input format, with 4D depth broadcast.

- Added a ``vminmax`` color-scale override for ``armoor-comp`` and
  ``armoor-data`` map/section outputs.

- Integrated eddy-detection decoding and diagnostics: ``eddy_pet``,
  ``eddy_sacso`` and ``eddy_shoot`` decoders, divergence/Okubo-Weiss/
  vorticity oceanvars, and a ``stats.pdf`` / ``diags.eddies`` module.

- Vertical interpolation (``vinterp``) now supports isopycnal levels on
  potential density (``pdens``), in addition to ``depth``/``dens``.

- ``open_decode_croco`` now supports CROCO output with an embedded grid
  (no separate grid file required).

Breaking changes
----------------

- The dependency on ``xoa.cf`` has been replaced by ``xoa.meta``.
  This enables installation via conda-forge. Users relying on internal
  ``xoa.cf`` APIs should migrate to ``xoa.meta``.

- ``metazones.cfg``'s ``vlevel``/``vrange``/``vfreq``/``bathy``/``trange_seq``
  are no longer flat strings parsed positionally; they are now named
  configobj subsections (e.g. ``[[vlevel]] vname=... levels=...``,
  ``[[vrange]] vref=... vname=... bins_min=... bins_max=...``). Existing
  ``metazones.cfg`` files must be migrated to the new subsection syntax.

Deprecations
------------

Refactoring
-----------

- Introduced a ``Comparison`` class hierarchy backing ``armoor-comp-*``,
  replacing the previous ad hoc per-comparison logic.

- Introduced a ``DataType`` hierarchy for ``armoor-data`` sources, with
  ``OutputProcessor`` and the plotter/climatology dispatch now routed
  through it (``DataType.outputs_params``).

- Generalized ``StagedDataset`` into a pipeline-context object, now
  carrying ``vlevel``/``vrange``/``trange``/``time`` alongside the data.

- ``open_decode``'s per-format ``elif`` chain was replaced by a
  ``Decoder`` registry (one class per input format, self-registering).

- Extracted ``output_suffix`` and exposed ``time``/``trange``/``vlevel``/
  ``vrange`` on ``ds.range``.

- Extracted a shared dispatch idiom and metazone-parameter validation
  used across ``armoor-comp``/``armoor-data``.

Bug fixes
---------

- Fixed a decoding error (``KeyError: 'ptemp'``) in satellite SST and
  other dataset loaders caused by ``xoa.meta`` selecting the wrong
  MetaSpecs during inference. Specs are now applied explicitly with
  ``cfspecs.decode(ds)`` instead of relying on the ``set_meta_specs``
  context manager.

- Fixed ``XoaCoordsError: Coordinate type not found`` when reordering
  dimensions after a curvilinear-to-rectilinear grid transform. Added
  ``axis`` attributes to all coordinate entries in the armoor CF
  configuration files so that ``xoa.meta`` can correctly resolve
  dimension types (X, Y, Z, T).

- Fixed non-deterministic ``XoaMetaError: Search failed`` errors: per-format
  CF configs (e.g. ``cf_hycom.cfg``) were registered without inheriting the
  default xoa meta specs, so an incomplete spec could be picked for
  unrelated datasets depending on filesystem glob order.

- Fixed ``validate_metazone_params`` mutating its input ``metazones`` dict
  in place, which corrupted later reads of the same dict in
  ``OutputProcessor`` and crashed with ``TypeError: argument of type
  'NoneType' is not iterable`` for any metazone without ``vlevel``/
  ``vfreq`` configured.

- Fixed three colocation/stats bugs surfaced by running comparisons
  against real (rather than synthetic) sample data: a stray ``npts1``
  dimension leaking from radius colocation for scalar references, a
  leftover singleton ``z`` dimension after single-level vertical
  colocation breaking the dims-signature match, and ``StatsComp``'s
  time-mean fallback silently dropping a drifter's time-varying lat/lon
  instead of averaging them.

- Fixed ``armoor-data`` crashing with an opaque
  ``'NoneType' object has no attribute 'to_dataset'`` on unresolvable
  ``oceanvars`` filter requests; now raises a clear error naming the
  offending variable.

- Fixed ``armoor-data`` crashing when a ``metazones.cfg`` section had no
  ``[outputs]`` (closes #258).

- Fixed incorrect handling of ``vfreq`` in ``metazones.cfg`` for
  ``armoor-data``.

- Fixed missing ``data_vars`` on ``maps``/``timeseries`` outputs when
  ``trange`` was configured (closes #253).

- Fixed a suffix collision in ``extract_suffix_from_filename`` where the
  ``z`` capture group was read from the wrong regex group and silently
  equaled ``time``, collapsing distinct ``vrange``/``vlevel`` bins into a
  single sort key and causing "Multi-dataset concatenation not
  implemented" errors.

- Fixed ``KeyError`` in ``get_output_vminmax`` when a config section name
  differs from its ``otype``.

- Fixed degenerate ESMF cells in the regridder: they are now ignored and
  unmapped points are set to ``NaN`` instead of producing garbage values.

- Fixed ``0``/``-999`` fill values in CROCO ``u``/``v`` leaking into the
  ``x_u``/``y_v`` grid shift and corrupting interpolated rho-grid values.

- Fixed HPC job logging: stdout and stderr are no longer merged, so
  ``job.out``/``job.err`` now reflect actual stdout/stderr instead of
  mixing routine logging with tracebacks.

- ``armoor-viewer``: fixed 2D scalar overlay misalignment on curvilinear/
  rotated grids (HYCOM/NEMO) by warping tiles onto their true per-vertex
  geography instead of stretching them across a straight lon/lat bbox.

- ``armoor-viewer``: fixed visible seams and blending artifacts between
  mesh triangles in the 2D scalar overlay.

- Dropped the ``copernicusmarine`` test dependency: the ``woom`` integration
  test workflow now fetches its bathymetry sample from the bundled
  ``_samples/`` data instead of calling the CMEMS API, removing the need for
  network access and CMEMS credentials in CI.

- Silenced a noisy ``argopy`` log line (``Using OFFLINE Argo Float
  implementation``) emitted whenever xarray built its backend registry,
  unrelated to the file actually being opened.

- Pinned ``xoa`` to its conda-forge release instead of an unpinned git
  dependency, avoiding CI resolving a different ``xoa`` commit than the
  local dev environment on every rebuild.

Documentation
-------------

- Added numpy-style English docstrings to the modules touched by the
  ``comp``/``data`` refactoring.
