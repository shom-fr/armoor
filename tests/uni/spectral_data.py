"""Synthetic data of known spectra, for the tests of armoor.spectra and
armoor.comp.spectra."""

import numpy as np
import pandas as pd
import xarray as xr


def power_law_ssh(slope, nt=3, ny=64, nx=72, seed=0, smooth=None):
    """SSH on a 1/20° grid whose isotropic spectrum is ~ k**slope.

    `smooth` (km) applies a Gaussian low-pass filter, like the effective
    resolution of a gridded altimetry product.
    """
    rng = np.random.default_rng(seed)
    dx_km = 5.0
    ky = np.fft.fftfreq(ny, dx_km)
    kx = np.fft.fftfreq(nx, dx_km)
    kk = np.hypot(ky[:, None], kx[None, :])
    kk[0, 0] = np.inf
    amp = kk ** ((slope - 1) / 2)
    if smooth:
        amp = amp * np.exp(-((kk * smooth) ** 2))
    data = np.array(
        [np.real(np.fft.ifft2(amp * np.exp(2j * np.pi * rng.random((ny, nx))))) for _ in range(nt)]
    )
    data = 0.1 * data / data.std()
    lat1d = 45 + np.arange(ny) * dx_km / 111.2
    lon1d = -10 + np.arange(nx) * dx_km / (111.2 * np.cos(np.radians(45)))
    lon, lat = np.meshgrid(lon1d, lat1d)
    return xr.Dataset(
        {"ssh": (("time", "y", "x"), data, {"units": "m"})},
        coords={
            "time": pd.date_range("2024-01-01", periods=nt, freq="D"),
            "lon": (("y", "x"), lon, {"standard_name": "longitude", "units": "degrees_east"}),
            "lat": (("y", "x"), lat, {"standard_name": "latitude", "units": "degrees_north"}),
        },
    )


def mooring(amp_m2, ndays=40, seed=0, name="mooring"):
    """Hourly temperature at one depth with an M2 tide of amplitude `amp_m2`."""
    rng = np.random.default_rng(seed)
    time = pd.date_range("2024-01-01", periods=24 * ndays, freq="h")
    hours = np.arange(time.size)
    temp = (
        14 + amp_m2 * np.cos(2 * np.pi * hours / 12.4206) + 0.01 * rng.standard_normal(hours.size)
    )
    return xr.Dataset(
        {"temp": (("time", "z"), temp[:, None], {"units": "degrees_C"})},
        coords={"time": time, "depth": ("z", [10.0]), "lon": -5.0, "lat": 47.0},
        attrs={"data_name": name, "vlevel": 10.0},
    )
