import logging
import warnings
from typing import ClassVar

import gsw
import xarray as xr
import numpy as np

from armoor import ArmoorError
from armoor.dispatch import MethodRegistry
from armoor.ranges import PERIOD_DIM

logger = logging.getLogger(__name__)


def _gsw_ufunc(func, *args):
    """Wrap a gsw function so it works with both numpy and dask arrays.

    gsw computes in float64 whatever the input type: the result is cast to
    float32 block by block, so that the blocks match the declared dtype.
    """

    def func32(*arrays):
        return func(*arrays).astype(np.float32)

    return xr.apply_ufunc(
        func32,
        *args,
        dask="parallelized",
        output_dtypes=[np.float32],
    )


def _p_from_depth(depth, lat):
    """Compute sea pressure from a positive depth array (numpy).

    Meant to be applied block by block: `gsw.p_from_z` raises an error when
    any height is above 5 m, which on a dask array computes the whole array
    just for this check, and fails on meaningless depths (e.g. land points
    of CROCO, whose depth is not masked). Such points are set to NaN.
    """
    z = -np.asarray(depth, dtype="float64")
    invalid = z > 5
    if invalid.any():
        warnings.warn(
            "Depths above 5 m over the surface found (land points?): pressure is set to NaN there",
            stacklevel=2,
        )
        z[invalid] = np.nan
    # Computed in float64, stored in float32: an error of 1e-3 dbar at most
    # at 6000 dbar, and half the memory of a 3D field.
    return gsw.conversions.p_from_z(z, lat).astype(np.float32)


def _set_attrs(da, name=None, **attrs):
    """Replace the attributes of a computed variable.

    The attributes of a variable computed from others are those of the
    first input by default (``xr.apply_ufunc``, arithmetic): they are
    replaced by the CF attributes of ``name`` in the generic CF specs of
    armoor (see `armoor.data.open_decode.format_cf`), updated with ``attrs``.
    """
    da.attrs = {}
    if name is not None:
        from armoor.data.open_decode import format_cf

        da.attrs = format_cf(da.rename(name)).attrs
    da.attrs.update(attrs)
    return da


def _convert(kind, *args, **kwargs):
    """Call :func:`xoa.thermdyn.convert_temp` or :func:`xoa.thermdyn.convert_sal`

    The result is float32, like the outputs of `_gsw_ufunc`: xoa computes in
    float64 whatever the input type.
    """
    import xoa.thermdyn as xthermdyn

    out = getattr(xthermdyn, f"convert_{kind}")(*args, **kwargs)
    return out.astype(np.float32, copy=False)


class OceanVars(MethodRegistry):
    """
    Sel or compute ocean variable from a dataset in a user-friendly format.

    Variables are dispatched by name via `call` (see
    `armoor.dispatch.MethodRegistry`).

    Parameters
    ----------
    xarray_obj : xarray.Dataset
    """

    _dispatch_label = "Ocean variable"

    #: varname (as used in comp_vars/oceanvars filters) -> sel_* method name.
    # Note that not all functions defined hereafter are stored in _VARNAME_METHODS (ex: cgeo)
    _VARNAME_METHODS = {
        "ssh": "sel_ssh",
        "bathy": "sel_bathy",
        "cdir": "sel_current_direction",
        "cspeed": "sel_current_speed",
        "u": "sel_current_zonal",
        "v": "sel_current_meridional",
        "ugos": "sel_ugos",
        "vgos": "sel_vgos",
        "u_mean_time": "sel_u_mean_time",
        "v_mean_time": "sel_v_mean_time",
        "ugos_mean_time": "sel_ugos_mean_time",
        "vgos_mean_time": "sel_vgos_mean_time",
        "ugosa": "sel_ugosa",
        "vgosa": "sel_vgosa",
        "ptemp": "sel_ptemp",
        "temp": "sel_temp",
        "sal": "sel_sal",
        "pres": "sel_pres",
        "pdens": "sel_pdens",
        "sndspeed": "sel_sndspeed",
        "mld": "sel_mld",
        "div": "sel_divergence",
        "okuboweiss": "sel_okuboweiss",
        "relvort": "sel_relvort",
        "sla": "sel_sla",
        "eke": "sel_eke",
        "ke": "sel_ke",
        "ke_geos": "sel_ke_geos",
        "mke": "sel_mke",
        "mke_geos": "sel_mke_geos",
    }

    #: Kinetic energy variants computed by `_compute_kinetic_energy`:
    #: velocity component names, the selectors that provide them, and attrs.
    #: Only the total-current ke has a CF standard name
    #: (specific_kinetic_energy_of_sea_water); the geostrophic/mean/eddy
    #: variants have none, so they only carry a long_name.
    _KE_CONFIGS: ClassVar[dict] = {
        "ke": {
            "u": "u",
            "v": "v",
            "ke": "ke",
            "long_name": "kinetic energy computed from u and v",
            "standard_name": "specific_kinetic_energy_of_sea_water",
            "selectors": ("sel_current_zonal", "sel_current_meridional"),
        },
        "ke_geos": {
            "u": "ugos",
            "v": "vgos",
            "ke": "ke_geos",
            "long_name": "geostrophic kinetic energy computed from SSH",
            "standard_name": None,
            "selectors": ("sel_ugos", "sel_vgos"),
        },
        "eke": {
            "u": "ugosa",
            "v": "vgosa",
            "ke": "eke",
            "long_name": "eddy kinetic energy computed from SLA",
            "standard_name": None,
            "selectors": ("sel_ugosa", "sel_vgosa"),
        },
        "mke": {
            "u": "u_mean_time",
            "v": "v_mean_time",
            "ke": "mke",
            "long_name": "mean kinetic energy computed from u and v",
            "standard_name": None,
            "selectors": ("sel_u_mean_time", "sel_v_mean_time"),
        },
        "mke_geos": {
            "u": "ugos_mean_time",
            "v": "vgos_mean_time",
            "ke": "mke_geos",
            "long_name": "mean geostrophic kinetic energy computed from SSH",
            "standard_name": None,
            "selectors": ("sel_ugos_mean_time", "sel_vgos_mean_time"),
        },
    }

    def __init__(self, ds):
        self.ds = ds
        self.methods = {}
        # Geostrophic currents are intermediates: kept here rather than in
        # self.ds, so they are neither saved nor compared (see _compute_geos).
        self._geos_cache = {}
        self.__post_init__()

    def sel(self, varname: str):
        """Select or compute an ocean variable by its comp_vars/filter name.

        Parameters
        ----------
        varname : str
            One of `_VARNAME_METHODS`'s keys (e.g. "ptemp", "sal", "mld").

        Returns
        -------
        xarray.DataArray or None
            Dispatches to the matching ``sel_*`` method via `call`.

        Raises
        ------
        ArmoorError
            If `varname` isn't a recognized ocean variable.
        """
        method_name = self._VARNAME_METHODS.get(varname)
        if method_name is None:
            raise ArmoorError(f"Unknown ocean variable '{varname}'")
        return self.call(method_name)

    def sel_ssh(self):
        """Select sea surface height from the dataset, if present."""
        if "ssh" in self.ds:
            return self.ds["ssh"]
        else:
            logger.warning("ssh not in dataset")

    def sel_bathy(self):
        """Select bathymetry from the dataset, if present."""
        if "bathy" in self.ds:
            return self.ds["bathy"]
        else:
            logger.warning("bathy not in dataset")

    def sel_current_direction(self):
        """Select or compute current direction (from u/v) in radians."""
        if "cdir" in self.ds:
            return self.ds["cdir"]
        elif set(("u", "v")).issubset(self.ds.data_vars):
            return _set_attrs(
                np.arctan2(self.ds.v, self.ds.u),
                long_name="Current direction, counterclockwise from east",
                units="radian",
            )
        else:
            logger.warning("cdir cannot be infered or computed")

    def sel_current_speed(self):
        """Select or compute current speed (from u/v)."""
        if "cspeed" in self.ds:
            return self.ds["cspeed"]
        elif set(("u", "v")).issubset(self.ds.data_vars):
            return _set_attrs((self.ds.u**2 + self.ds.v**2) ** 0.5, "cspeed")
        else:
            logger.warning("cspeed cannot be infered or computed")

    def sel_current_zonal(self):
        """Select or compute the zonal current component (u)."""
        if "u" in self.ds:
            return self.ds["u"]
        elif set(("cdir", "cspeed")).issubset(self.ds.data_vars):
            return self.ds.cspeed * np.cos(self.ds.cdir * np.pi / 180.0)
        else:
            logger.warning("u cannot be infered or computed")

    def sel_current_meridional(self):
        """Select or compute the meridional current component (v)."""
        if "v" in self.ds:
            return self.ds["v"]
        elif set(("cdir", "cspeed")).issubset(self.ds.data_vars):
            return self.ds.cspeed * np.sin(self.ds.cdir * np.pi / 180.0)
        else:
            logger.warning("v cannot be infered or computed")

    def _mean_over_period(self, da, name):
        """Average `da` over its whole "time" axis, onto a size-1 `period` dim.

        The result is not stored in the dataset: it lives on the
        `armoor.ranges.PERIOD_DIM` dimension (one value: the mid-time of the
        averaged window), which cannot share a dataset with the "time"-
        dependent variables without being split apart downstream (see
        `armoor.comp.coloc._process_single_product`).

        Parameters
        ----------
        da : xarray.DataArray or None
            Variable to average.
        name : str
            Name given to the averaged variable (used in log messages too).

        Returns
        -------
        xarray.DataArray or None
            None when `da` is None or has no "time" dimension.
        """
        if da is None or "time" not in da.dims:
            logger.warning(f"{name} cannot be infered or computed")
            return None
        mean = da.mean("time", keep_attrs=True)
        mean = mean.expand_dims({PERIOD_DIM: [da["time"].mean().values]})
        mean[PERIOD_DIM].attrs["long_name"] = "middle of the averaging period"
        mean.name = name
        return mean

    def sel_u_mean_time(self):
        """Compute the zonal current (u) averaged over the whole period."""
        return self._mean_over_period(self.sel_current_zonal(), "u_mean_time")

    def sel_v_mean_time(self):
        """Compute the meridional current (v) averaged over the whole period."""
        return self._mean_over_period(self.sel_current_meridional(), "v_mean_time")

    def _compute_geos(self, source, prefix):
        """Compute geostrophic current components from a sea level variable.

        The components are returned, not stored in the dataset: they are
        intermediates of ke_geos/mke_geos/eke, which must not end up in the
        colocation files nor be compared themselves. They are cached on this
        accessor instead, so computing several energies from the same sea
        level only calls `xoa.dyn.get_geos` once. The cache is keyed on the
        source's underlying array (not its Variable, which xarray re-wraps on
        every dataset assignment), so replacing the source invalidates it.

        Parameters
        ----------
        source : {"ssh", "sla"}
            Sea level variable to derive the currents from ("sla" is itself
            derived from "ssh" if needed, see `sel_sla`).
        prefix : str
            Suffix of the returned names ("gos" -> ugos/vgos, "gosa" ->
            ugosa/vgosa).

        Returns
        -------
        tuple of (xarray.DataArray or None, xarray.DataArray or None)
            ``(u, v)``; components already present in the dataset are
            returned as is.
        """
        u_name = f"u{prefix}"
        v_name = f"v{prefix}"

        # Components provided by the dataset itself are used as is.
        if u_name in self.ds and v_name in self.ds:
            return self.ds[u_name], self.ds[v_name]

        src = self.sel_sla() if source == "sla" else self.ds.get(source)
        if src is None:
            logger.warning(f"Cannot compute {u_name} and {v_name}: {source} is unavailable")
            return None, None

        cached = self._geos_cache.get(prefix)
        if cached is not None and cached[0] is src.variable._data:
            return cached[1], cached[2]

        logger.info(f"Compute {u_name} and {v_name} from {source}")

        from xoa.dyn import get_geos

        u, v = get_geos(src)

        u.name = u_name
        u.attrs["units"] = "m s-1"

        v.name = v_name
        v.attrs["units"] = "m s-1"

        self._geos_cache[prefix] = (src.variable._data, u, v)
        return u, v

    def sel_ugos(self):
        """Compute or retrieve the geostrophic zonal current from ssh (not stored)."""
        return self._compute_geos("ssh", "gos")[0]

    def sel_vgos(self):
        """Compute or retrieve the geostrophic meridional current from ssh (not stored)."""
        return self._compute_geos("ssh", "gos")[1]

    def sel_ugos_mean_time(self):
        """Compute the geostrophic zonal current (from ssh) averaged over the whole period."""
        return self._mean_over_period(self.sel_ugos(), "ugos_mean_time")

    def sel_vgos_mean_time(self):
        """Compute the geostrophic meridional current (from ssh) averaged over the whole period."""
        return self._mean_over_period(self.sel_vgos(), "vgos_mean_time")

    def sel_ugosa(self):
        """Compute or retrieve the geostrophic zonal current anomaly from sla (not stored)."""
        return self._compute_geos("sla", "gosa")[0]

    def sel_vgosa(self):
        """Compute or retrieve the geostrophic meridional current anomaly from sla (not stored)."""
        return self._compute_geos("sla", "gosa")[1]

    def sel_ptemp(self):
        """Select or compute potential temperature from the dataset.

        Falls back to computing it from in-situ temperature, salinity and
        pressure via `xoa.thermdyn.convert_temp` when ``ptemp`` isn't
        already present.

        Returns
        -------
        xarray.DataArray or None
            None if neither ``ptemp`` nor (``temp`` + salinity) is available.
        """
        if "ptemp" in self.ds:
            return self.ds["ptemp"]
        elif "temp" in self.ds:
            sal = self.sel_sal()
            if isinstance(sal, xr.DataArray):
                ptemp = _convert(
                    "temp", self.ds.temp, "ptemp", "temp", sal, "psal", **self._get_location()
                )
                ptemp.attrs = {}
                ptemp.attrs["standard_name"] = "sea_water_potential_temperature"
                ptemp.attrs["units"] = "degrees_celsius"
                ptemp.attrs["long_name"] = "Potential temperature"
                return ptemp
            else:
                logger.warning("No salinity found, potential temperature cannot be computed.")
                return None

    def sel_temp(self):
        """
        Select temperature from the dataset.

        Returns
        -------
        xarray.DataArray
            Data array containing temperature.
        """
        if "temp" in self.ds:
            return self.ds["temp"]
        if "ptemp" in self.ds:
            sal = self.sel_sal()
            pres = self.sel_pres()
            if not isinstance(sal, xr.DataArray) or not isinstance(pres, xr.DataArray):
                logger.warning(
                    "No salinity or pressure found, in situ temperature cannot be computed."
                )
                return None
            ptemp = self.sel_ptemp()
            temp = _convert("temp", ptemp, "temp", "ptemp", sal, "psal", **self._get_location())
            return _set_attrs(temp, "temp")

    def sel_sal(self):
        """
        Select or compute salinity from the dataset.

        Falls back to computing practical salinity from raw conductivity
        (``conduct``, in mS/cm -- the unit `gsw.SP_from_C` expects
        directly, no conversion needed) when ``sal`` isn't already
        present, e.g. for ODAR-decoded towed-CTD sections (seasoar,
        scanfish, ...), which only carry the raw sensor conductivity.

        Returns
        -------
        xarray.DataArray or None
            Data array containing salinity, or None if neither salinity
            nor conductivity (plus temperature and pressure) is available.
        """
        if "sal" in self.ds:
            return self.ds["sal"]
        if "conduct" in self.ds and "temp" in self.ds:
            pres = self.sel_pres()
            if not isinstance(pres, xr.DataArray):
                logger.warning("No pressure found, salinity cannot be computed from conductivity.")
                return None
            sal = _gsw_ufunc(gsw.SP_from_C, self.ds.conduct, self.ds.temp, pres)
            sal.attrs["standard_name"] = "sea_water_salinity"
            sal.attrs["long_name"] = "Practical salinity"
            sal.attrs["units"] = "1e-3"
            return sal
        return None

    def _get_location(self):
        """Heights, latitudes and longitudes for :mod:`xoa.thermdyn`

        The heights are computed from the pressure of :meth:`sel_pres`, measured or
        computed from the depth, so that xoa, which computes the pressure from the
        heights, finds it back.

        Returns
        -------
        dict
            ``z``, ``lat`` and ``lon`` keyword arguments, when available.
        """
        location = {name: self.ds[name] for name in ("lat", "lon") if name in self.ds}
        pres = self.sel_pres()
        if isinstance(pres, xr.DataArray) and "lat" in location:
            # Heights, declared positive up: without it, xoa guesses the convention
            # from the values, and a single positive height (a slightly negative
            # pressure near the surface, as found in Argo profiles) makes it take all
            # of them for depths and flip their sign
            location["z"] = _gsw_ufunc(gsw.z_from_p, pres, location["lat"]).assign_attrs(
                positive="up"
            )
        return location

    def sel_pres(self):
        """Select or compute sea pressure from the dataset.

        Falls back to computing it from depth and mean latitude via
        `gsw.conversions.p_from_z` when ``pres`` isn't already present;
        the result is cached on `self.ds` to avoid recomputing it (e.g.
        `sel_pdens` calls this multiple times via `sel_ptemp`).

        Returns
        -------
        xarray.DataArray or None
            None if neither ``pres`` nor (``depth`` + ``lat``) is available.
        """
        if "pres" in self.ds:
            return self.ds["pres"]
        elif "depth" in self.ds:
            # Use mean latitude to avoid broadcasting depth against lat's
            # spatial dimensions, which can create huge intermediate arrays
            # on gridded products. The lat dependence in p_from_z is only
            # a minor gravity correction (~0.5%).
            if "lat" not in self.ds:
                logger.warning("pressure cannot be computed")
                return None
            # Fill values left in lat (e.g. land tiles of CROCO) are ignored.
            lat = self.ds.lat
            lat = float(lat.where(abs(lat) <= 90.0).mean())
            pres = xr.apply_ufunc(
                _p_from_depth,
                self.ds.depth,
                kwargs={"lat": lat},
                dask="parallelized",
                output_dtypes=[np.float32],
            )
            pres = _set_attrs(pres, "pres")
            # Cache to avoid recomputing (sel_pdens calls sel_pres
            # multiple times via sel_ptemp / SA_from_SP).
            self.ds["pres"] = pres
            return self.ds["pres"]

    def sel_pdens(self, ref_dens=None):
        """
        Select density from the dataset.

        Returns
        -------
        xarray.DataArray
            Data array containing density.
        """
        if "pdens" not in self.ds:
            sal = self.sel_sal()
            pres = self.sel_pres()
            if not isinstance(pres, xr.DataArray):
                logger.warning("Potential density cannot be computed")
                return None
            if not isinstance(sal, xr.DataArray):
                logger.warning("Potential density cannot be computed")
                return None
            ptemp = self.sel_ptemp()
            location = self._get_location()
            asal = _convert("sal", sal, "asal", "psal", **location)
            ctemp = _convert("temp", ptemp, "ctemp", "ptemp", sal, "psal", **location)
            del ptemp
            if asal is not None and ctemp is not None:
                if ref_dens is None or ref_dens not in [
                    0,
                    1000,
                    2000,
                    3000,
                    4000,
                ]:
                    logger.warning(
                        "You did not specify the vertical reference to compute the potential density. "
                        "Please define reference_density in the configuration file, with values among 0, 1000, 2000, 3000 and 4000 dbar."
                        "The reference will be 0 dbar here."
                    )
                    func = gsw.sigma0
                elif ref_dens == 0:
                    func = gsw.sigma0
                elif ref_dens == 1000:
                    func = gsw.sigma1
                elif ref_dens == 2000:
                    func = gsw.sigma2
                elif ref_dens == 3000:
                    func = gsw.sigma3
                elif ref_dens == 4000:
                    func = gsw.sigma4
                pdens = _gsw_ufunc(func, asal, ctemp)
                pres_ref = 0 if func is gsw.sigma0 else ref_dens
                pdens = _set_attrs(pdens, "pdens", reference_pressure=f"{pres_ref} dbar")
                if pres_ref != 0:  # sea_water_sigma_theta is referenced to 0 dbar
                    del pdens.attrs["standard_name"]
                    pdens.attrs["long_name"] += f" referenced to {pres_ref} dbar"
                self.ds["pdens"] = pdens
            else:
                logger.warning(
                    "Caution, potential density could not be computed, ptemp or sal are missing."
                )
                return None
        return self.ds["pdens"]

    def sel_sndspeed(self):
        """
        Compute the sound speed.

        Returns
        -------
        xarray.DataArray
            Data array containing the sound speed.
        """
        # Verify all the required variables are included in the dataset
        ptemp = self.sel_ptemp()
        sal = self.sel_sal()
        if not isinstance(ptemp, xr.DataArray):
            logger.warning("Potential density cannot be computed")
            return None
        if not isinstance(sal, xr.DataArray):
            logger.warning("Potential density cannot be computed")
            return None
        pres = self.sel_pres()
        location = self._get_location()
        cons_temp = _convert("temp", ptemp, "ctemp", "ptemp", sal, "psal", **location)
        asal = _convert("sal", sal, "asal", "psal", **location)
        snd_speed = _set_attrs(_gsw_ufunc(gsw.sound_speed, asal, cons_temp, pres), "sndspeed")
        self.ds["sndspeed"] = snd_speed
        return self.ds["sndspeed"]

    def sel_mld(self):
        """
        Compute the mixed layer depth.

        Returns
        -------
        xarray.DataArray
            Data array containing the mixed layer depth.
        """
        from xoa.thermdyn import mixed_layer_depth

        logger.info("COMPUTE MLD")
        if "mld" not in self.ds:
            ptemp = self.sel_ptemp()
            if not isinstance(ptemp, xr.DataArray):
                logger.warning("Potential temperature cannot be computed")
                return None
            if "depth" not in self.ds:
                logger.warning("No depth coordinate found, mixed layer depth cannot be computed")
                return None
            # armoor.data.open_decode.register_cf() registers per-format CF
            # specs (cmems_argo, cmems_model, ...) into xoa's global meta
            # specs registry. Without this, xoa.meta.get_meta_specs infers
            # the "best matching" spec for ptemp from its coordinate names,
            # which can select a per-format spec that doesn't declare
            # "depth" as a coordinate (e.g. cmems_model only knows lon/lat),
            # making xoa.thermdyn.mixed_layer_depth fail with
            # "No depth coordinate found" even though ptemp does carry a
            # valid CF depth coordinate. Force xoa's generic default specs
            # so the depth coordinate is always recognized.
            ptemp = ptemp.copy()
            ptemp.encoding["meta_specs"] = "default"
            mld = _set_attrs(mixed_layer_depth(ptemp, method='deltatemp'), "mld")
            self.ds["mld"] = mld

        return self.ds["mld"]

    def sel_cgeo(self, p_ref=0.0):
        """
        Compute the geostrophic current normal to a hydrological section,
        via dynamic height (`gsw.geo_strf_dyn_height` +
        `gsw.geostrophic_velocity`).

        Not dispatched through `sel`/`_VARNAME_METHODS` like every other
        variable here: it collapses the along-track dimension from N
        stations to N-1 station *pairs* (one velocity between each pair of
        consecutive profiles, by construction oriented perpendicular to the
        line joining them), so it can't be assigned back onto `self.ds`'s
        own "time" dim the way `compute_oceanvars`'s generic loop assumes.
        Called directly by `armoor.comp.comparison.CompHydrosection`, which
        merges the result (dims ``("pair", "z")``) into the dataset as a
        new variable on a new dim instead.

        Parameters
        ----------
        p_ref : float, optional
            Reference sea pressure (dbar) for the dynamic height
            calculation -- the depth at which the geostrophic velocity is
            assumed to be zero. Defaults to 0 dbar (referenced to the sea
            surface).

        Returns
        -------
        xarray.DataArray or None
            Geostrophic velocity (m/s), dims ``("pair", "z")``, with
            ``lon``/``lat`` coordinates on ``"pair"`` at the midpoint of
            each consecutive station pair. None if there are fewer than 2
            stations or salinity/temperature/pressure/position aren't all
            available.
        """
        if "time" not in self.ds.dims or self.ds.sizes["time"] < 2:
            logger.warning("Fewer than 2 stations, geostrophic velocity cannot be computed.")
            return None
        sal = self.sel_sal()
        ptemp = self.sel_ptemp()
        pres = self.sel_pres()
        if not all(isinstance(x, xr.DataArray) for x in (sal, ptemp, pres)):
            logger.warning(
                "Missing salinity, potential temperature or pressure, "
                "geostrophic velocity cannot be computed."
            )
            return None
        if "lon" not in self.ds.coords or "lat" not in self.ds.coords:
            logger.warning("No lon/lat found, geostrophic velocity cannot be computed.")
            return None

        # pres/depth (unlike sal/ptemp) can be "z"-only -- e.g. a gridded
        # model product's own depth grid doesn't vary per time step, so
        # sel_pres()'s p_from_z fallback never gains a "time" dim. Broadcast
        # everything (including depth, if present, for the mid-pair depth
        # coordinate below) onto a shared (time, z) shape before handing
        # plain numpy arrays to gsw, which does no dim-aware broadcasting.
        has_depth = "depth" in self.ds.coords
        depth = self.ds["depth"] if has_depth else xr.zeros_like(pres)
        sal, ptemp, pres, depth = xr.broadcast(sal, ptemp, pres, depth)

        # Station pairs must follow the track in chronological order --
        # not guaranteed by storage order.
        order = np.argsort(self.ds["time"].values)
        lon = np.atleast_1d(self.ds.lon.values)[order]
        lat = np.atleast_1d(self.ds.lat.values)[order]
        sal_vals = sal.transpose("z", "time").values[:, order]
        ptemp_vals = ptemp.transpose("z", "time").values[:, order]
        pres_vals = pres.transpose("z", "time").values[:, order]
        depth_vals = depth.transpose("z", "time").values[:, order]

        sa = gsw.SA_from_SP(sal_vals, pres_vals, lon[np.newaxis, :], lat[np.newaxis, :])
        ct = gsw.CT_from_pt(sa, ptemp_vals)
        geo_strf = gsw.geo_strf_dyn_height(sa, ct, pres_vals, p_ref=p_ref, axis=0)
        vel, mid_lon, mid_lat = gsw.geostrophic_velocity(geo_strf, lon, lat, p=pres_vals)
        depth_pair = 0.5 * (depth_vals[:, :-1] + depth_vals[:, 1:])

        coords = {"lon": ("pair", mid_lon), "lat": ("pair", mid_lat)}
        if has_depth:
            coords["depth"] = (("z", "pair"), depth_pair)
        cgeo = xr.DataArray(
            vel.astype(np.float32),
            dims=("z", "pair"),
            coords=coords,
        ).transpose("pair", "z")
        cgeo.attrs["standard_name"] = "normal_geostrophic_current"
        cgeo.attrs["long_name"] = "Geostrophic current normal to the section"
        cgeo.attrs["units"] = "m s-1"
        return cgeo

    def sel_divergence(self):
        """
        Compute the divergence of the flow.

        Returns
        -------
        xarray.DataArray
            Data array containing the divergence.
        """
        if "div" in self.ds:
            return self.ds["div"]
        elif set(("u", "v")).issubset(self.ds.data_vars):
            from xoa.dyn import get_div

            return get_div(self.ds.u, self.ds.v)
        else:
            logger.warning("Divergence cannot be infered or computed")

    def sel_okuboweiss(self):
        """
        Compute the Okubo-Weiss parameter.

        Returns
        -------
        xarray.DataArray
            Data array containing the Okubo-Weiss.
        """
        if "okuboweiss" in self.ds:
            return self.ds["okuboweiss"]
        elif set(("u", "v")).issubset(self.ds.data_vars):
            from xoa.dyn import get_okuboweiss

            return get_okuboweiss(self.ds.u, self.ds.v)
        else:
            logger.warning("Okubo-Weiss cannot be infered or computed")

    def sel_relvort(self):
        """
        Compute the relative vorticity.

        Returns
        -------
        xarray.DataArray
            Data array containing the relative vorticity.
        """
        if "relvort" in self.ds:
            return self.ds["relvort"]
        elif set(("u", "v")).issubset(self.ds.data_vars):
            from xoa.dyn import get_relvort

            return get_relvort(self.ds.u, self.ds.v)
        else:
            logger.warning("Relative vorticity cannot be infered or computed")

    def sel_sla(self):
        """Select the sea level anomaly, or compute it from ssh.

        When computed, sla is the anomaly of ssh against its mean over the
        dataset's whole time axis (the colocated period), and is stored in
        the dataset since it is a compared variable.

        Returns
        -------
        xarray.DataArray or None
            Sea level anomaly in m, or None if neither sla nor ssh is
            available.
        """
        if "sla" in self.ds.data_vars:
            logger.debug("sla already in the dataset")
            return self.ds["sla"]
        if "ssh" in self.ds.data_vars:
            logger.debug("Compute sla from ssh")
            if self.ds["ssh"].sizes.get("time", 0) < 2:
                # The anomaly is taken against the mean over the available
                # time steps: with a single one, sla (and so eke) is 0.
                logger.warning(
                    "sla computed from ssh over a single time step: "
                    "sla and eke will be zero everywhere"
                )
            sla = self.ds["ssh"] - self.ds["ssh"].mean("time")
            sla.attrs["standard_name"] = "sea_level_anomaly"
            sla.attrs["long_name"] = "Sea level anomaly computed from adt or ssh"
            sla.attrs["units"] = "m"
            self.ds["sla"] = sla
            return self.ds["sla"]
        logger.warning("sla cannot be infered or computed")
        return None

    def _compute_kinetic_energy(self, velocity_type="ke"):
        """Compute kinetic energy from total current or geostrophic velocities.

        Parameters
        ----------
        velocity_type : str
            "ke"     : uses u and v.
            "ke_geos" : uses ugos and vgos computed from ssh.
            "eke"         : uses ugosa and vgosa computed from sla.
            "mke"     : uses u_mean_time and v_mean_time.
            "mke_geos" : uses ugos_mean_time and vgos_mean_time computed from ssh.
        Returns
        -------
        xr.DataArray or None
            Kinetic energy per unit mass in m2 s-2.
        """
        if velocity_type not in self._KE_CONFIGS:
            raise ValueError(
                f"Unknown velocity_type '{velocity_type}'. Choose from {list(self._KE_CONFIGS)}."
            )

        config = self._KE_CONFIGS[velocity_type]
        u_name = config["u"]
        v_name = config["v"]
        ke_name = config["ke"]

        # Return cached kinetic energy if available
        if ke_name in self.ds:
            logger.debug(f"{ke_name} already in the dataset")
            return self.ds[ke_name]

        # Retrieve or compute velocity components. Use the selectors' return
        # values rather than re-reading self.ds: some of them (the
        # *_mean_time ones) deliberately don't store their result.
        u = self.ds.get(u_name)
        v = self.ds.get(v_name)
        if config["selectors"] is not None:
            if u is None:
                logger.info(f"Retrieving {u_name} using {config['selectors'][0]}()")
                u = getattr(self, config["selectors"][0])()
            if v is None:
                logger.info(f"Retrieving {v_name} using {config['selectors'][1]}()")
                v = getattr(self, config["selectors"][1])()

        # Check that velocity components are available
        if u is None or v is None:
            logger.warning(
                f"Cannot compute {ke_name}: '{u_name}' or '{v_name}' is missing from the dataset."
            )
            return None

        if not isinstance(u, xr.DataArray) or not isinstance(v, xr.DataArray):
            logger.warning(
                f"Cannot compute {ke_name}: "
                f"'{u_name}' and '{v_name}' must be xarray.DataArray objects."
            )
            return None

        logger.info(f"compute {ke_name} from {u_name} and {v_name}")
        # Compute kinetic energy per unit mass
        ke = 0.5 * (u**2 + v**2)
        ke.name = ke_name

        ke.attrs = {"long_name": config["long_name"], "units": "m2 s-2"}
        if config["standard_name"]:
            ke.attrs["standard_name"] = config["standard_name"]

        self.ds[ke_name] = ke

        logger.info(f"{ke_name} successfully computed")

        return self.ds[ke_name]

    def sel_eke(self):
        """
        Compute Eddy Kinetic Energy (EKE) from SLA.

        Returns
        -------
        xarray.DataArray or None
            EKE data array.
        """
        return self._compute_kinetic_energy("eke")

    def sel_ke(self):
        """
        Compute Kinetic Energy (KE) from u and v (ie. total current).

        Returns
        -------
        xarray.DataArray or None
            KE data array.
        """
        return self._compute_kinetic_energy("ke")

    def sel_ke_geos(self):
        """
        Compute Kinetic Energy (KE) from geostrophic u and v.

        Returns
        -------
        xarray.DataArray or None
            KE data array.
        """
        return self._compute_kinetic_energy("ke_geos")

    def sel_mke(self):
        """
        Compute Mean Kinetic Energy (MKE) from u and v (ie. total current).

        Returns
        -------
        xarray.DataArray or None
            MKE data array.
        """
        return self._compute_kinetic_energy("mke")

    def sel_mke_geos(self):
        """
        Compute Mean Kinetic Energy (MKE) from geostrophic u and v.

        Returns
        -------
        xarray.DataArray or None
            MKE data array.
        """
        return self._compute_kinetic_energy("mke_geos")
