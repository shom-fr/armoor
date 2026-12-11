"""Plot functions."""

# matplotlib, scipy and gridspec are imported lazily (inside each function)
# to avoid the several-second NFS penalty on HPC clusters where hundreds of
# .py/.so files are stat'd during a standard matplotlib/__init__.py traversal.
import re

import numpy as np
import pandas as pd
from datetime import datetime
from typing import Literal

from armoor import ArmoorError


def get_output_vminmax(cfg_outputs, output):
    """Extract the configured vminmax mapping for one output, if any.

    Shared by `armoor.data.plot.main_plot` and `armoor.comp.plot.main_plot`,
    both of which call this once per output name while flattening their
    ``{otype: {metazone: [paths]}}`` input into per-file plot tasks.

    `cfg_outputs` is keyed by the user-chosen config *section* name (e.g.
    ``"global_dispersion"``), not by `output` -- `output` is an *otype*
    string (e.g. ``"diagdisp_glob"``), a field *inside* each section, and
    the two only coincide when a user happens to name a section after its
    otype. So this scans section values for the one whose ``otype``
    matches, rather than indexing `cfg_outputs` directly with `output`.

    Parameters
    ----------
    cfg_outputs : dict or None
        Mapping of config section name to its output configuration (may
        hold ``otype``/``vminmax`` entries), e.g. ``cfg["outputs"]`` from
        `DATA_INI`/`COMP_INI`. ``None`` when no config is available (e.g.
        HPC --plot-only calls that predate this option).
    output : str
        Otype to look up (e.g. ``"maps"``, ``"diagdisp_glob"``).

    Returns
    -------
    dict or None
        Mapping of variable name to a ``(vmin, vmax)`` pair, or ``None``.
    """
    return get_output_option(cfg_outputs, output, "vminmax")


def get_output_option(cfg_outputs, output, key):
    """Extract one option of the config section of an otype, if any.

    See `get_output_vminmax` for how the section is found.

    Parameters
    ----------
    cfg_outputs : dict or None
        Mapping of config section name to its output configuration.
    output : str
        Otype to look up (e.g. ``"maps"``).
    key : str
        Option name (e.g. ``"vminmax"``, ``"variables"``).

    Returns
    -------
    object or None
        The option value, or ``None`` when absent.
    """
    if not cfg_outputs:
        return None
    for section in cfg_outputs.values():
        if hasattr(section, "get") and section.get("otype") == output:
            return section.get(key)
    return None


def format_two_times(times_str: str, attr: Literal["tbound", "trange", "period"] = "trange"):
    """Format a string of two datetimes (e.g. ``"t1_t2"``) for display/filenames,
    either bracketed for ``trange`` attr or non-bracketed for ``period`` or
    ``tbound`` attr.

    Parameters
    ----------
    times_str: str
        A string containing two datetimes separated by an underscore, as set
        by `armoor.ranges.trange_seq` or `armoor.ranges.period_label`,
        or set in format_time_label.
    attr : Literal["tbound", "trange", "period"]
        The attribute type, either ``tbound``, ``trange`` or ``period``.

    Returns
    -------
    tuple of str
        ``(title_str, filename_safe_str)`` -- e.g.

        - for tbound :
        ``("[ 2020-01-01T00:00 - 2020-01-31T00:00 ]", "2020-01-01T00-00_2020-01-31T00-00")``,
        - for trange :
        ``("[ 2020-01-01T00:00 - 2020-01-31T00:00 [", "_trange_2020-01-01T00-00_2020-01-31T00-00")``,
        - for period :
        ``("mean over [ 2020-01-01T00:00 - 2020-01-31T00:00 ]", "_period_2020-01-01T00-00_2020-01-31T00-00")``.
    """
    t1, t2 = [pd.to_datetime(t).strftime('%Y-%m-%dT%H:%M') for t in times_str.strip('[').split('_')]
    title_str = f"{t1} - {t2}"
    suffix_str = re.sub(':', '-', f'{t1}_{t2}')
    if attr == "tbound":
        return f"[ {title_str} ]", f"_{suffix_str}"
    if attr == "trange":
        return f"[ {title_str} [", f"_trange_{suffix_str}"
    if attr == "period":
        return f"mean over [ {title_str} ]", f"_period_{suffix_str}"


def format_time_label(attrs, ds=None, allow_clim_month=False):
    """Build the temporal part of a figure title/filename from range attrs.

    Shared by `armoor.data.plot` and `armoor.comp.plot`, which independently
    tag output datasets with the same attrs set by `armoor.ranges`:
    ``trange`` (a date range, from `trange_seq`) takes priority over
    ``time`` (a single per-day timestamp, from `tfreq`) -- both must be
    checked, since a `tfreq`-configured metazone (e.g. a native daily
    split) never sets `trange`, and skipping it means every native
    timestep's figure silently shares one filename.

    Parameters
    ----------
    attrs : dict
        A dataset's ``.attrs``.
    ds : xarray.Dataset, optional
        Consulted for a single "time" value as a last resort, when neither
        `trange` nor `time` is set but `ds` still has exactly one time
        step (e.g. a single-date comparison with no range/tfreq config).
    allow_clim_month : bool
        Whether to fall back to a ``clim_month`` attr (set for climatology
        references, e.g. WOA18, when comparing against a multi-time
        product with no overlapping time step -- see
        `armoor.comp.stats.StatsComp.get_diff`).

    Returns
    -------
    tuple of str
        ``(xtitle_part, ncname_part)`` -- empty strings when nothing
        applies; `ncname_part` already includes its leading ``"_"``.
    """
    trange = attrs.get("trange")
    tfreq = attrs.get("time")
    period = attrs.get("period")
    if period:
        return format_two_times(period, attr="period")
    if trange:
        return format_two_times(trange, attr="trange")
    if tfreq:
        return tfreq, f"_{tfreq}"
    # Include any kind of dataset (unique timestamps, or not -- like eddies) with np.unique
    if ds is not None and ('time' in ds.dims or 'time' in ds.coords):
        if np.unique(ds.time).shape[0] == 1:
            time_str = f"{pd.to_datetime(np.unique(ds.time)[0]):%Y-%m-%dT%H:%M}"
            return time_str, f"_{re.sub(':', '-', f'{time_str}')}"
        if np.unique(ds.time).shape[0] > 1:  # tbound or no timebound
            unq = np.unique(ds.time)
            t1 = datetime.strftime(pd.to_datetime(unq[0]), "%Y%m%d")
            t2 = datetime.strftime(pd.to_datetime(unq[-1]), "%Y%m%d")
            return format_two_times(f"{t1}_{t2}", attr="tbound")
            del unq, t1, t2
    if allow_clim_month and "clim_month" in attrs:
        import calendar

        return calendar.month_name[attrs["clim_month"]], f"_m{attrs['clim_month']:02d}"

    return "", ""


def format_vertical_label(attrs, allow_vrange=True):
    """Build the vertical part of a figure title/filename from range attrs.

    Shared by `armoor.data.plot` and `armoor.comp.plot`: ``vlevel`` (a
    single depth, from `armoor.ranges.vlevels`) takes priority over
    ``vrange`` (a depth bin, from `armoor.ranges.vrange`).

    Parameters
    ----------
    attrs : dict
        A dataset's ``.attrs``.
    allow_vrange : bool
        Whether to fall back to a ``vrange`` attr when there's no
        ``vlevel``. Some otypes (e.g. a single-point vertical profile
        selection) only ever carry ``vlevel`` and don't need the fallback.

    Returns
    -------
    tuple of str
        ``(xtitle_part, ncname_part)`` -- empty strings when neither attr
        is set; `ncname_part` already includes its leading ``"_"``.
    """
    vlevel = attrs.get("vlevel")
    if vlevel is not None:
        if isinstance(vlevel, list):
            vlevel = vlevel[0]
        return f" \n depth={vlevel}m", f"_{vlevel}"
    if allow_vrange:
        vrange = attrs.get("vrange")
        if vrange is not None:
            if isinstance(vrange, list):
                vrange = vrange[0]
            return f"\n depth=[{vrange}]m", f"_{vrange}"
    return "", ""


def _get_plt():
    """Return matplotlib.pyplot, applying the armoor style on first import."""
    import matplotlib.pyplot as _plt

    _plt.style.use('seaborn-v0_8-whitegrid')
    return _plt


def create_figure(width, height):
    """
    Creates and returns a Matplotlib Figure object with the specified dimensions.

    Parameters
    ----------
    width : float
        Width of the figure in inches.
    height : float
        Height of the figure in inches.

    Returns
    -------
    matplotlib.figure.Figure
        Matplotlib Figure object.
    """
    plt = _get_plt()
    fig = plt.figure(figsize=(width, height))
    return fig


def create_subplots(
    nrows=None,
    ncols=None,
    layout_type=None,
    figsize=(8, 10),
    x_label='X-axis',
    y_label='Y-axis',
    title='Subplots',
    sharex=False,
    sharey=False,
    projection=None,
):  # noqa: E501
    """Create and return a figure with a specified number of subplots arranged in a grid.

    Parameters
    ----------
    nrows: int
        Number of rows in the subplot grid.
    ncols: int
        Number of columns in the subplot grid.
    figsize: tuple, optional
        Figure size (width, height) in inches. Default is (10, 8).
    x_label: str, optional
        Label for the x-axis. Default is 'X-axis'.
    y_label: str, optional
        Label for the y-axis. Default is 'Y-axis'.
    title: str, optional
        Title of the plot. Default is 'Subplots'.
    sharex: bool, optional
        Whether to share the x-axis across subplots. Default is False.
    sharey: bool, optional
        Whether to share the y-axis across subplots. Default is False.

    Returns
    -------
    tuple
        A tuple containing the Figure object and an array of Axes objects.
    """
    # Create a figure and a set of subplots
    # fig, axes = plt.subplots(
    #     nrows=nrows,
    #     ncols=ncols,
    #     figsize=figsize,
    #     sharex=sharex,
    #     sharey=sharey,
    #     subplot_kw=subplot_kw)

    # if ncols == 1 and nrows > 1:
    #     axes = axes.reshape(-1, 1)

    # # Set a common title for the entire figure
    # fig.suptitle(title)
    # # Set labels for each subplot, conditionally based on sharex and sharey
    # if sharex:
    #     if ncols < 2:
    #         for ax in axes[-1]:
    #             ax.set_xlabel(x_label)
    #         for row in axes[:-1]:
    #             for ax in row:
    #                 ax.set_xlabel('')
    #     else:
    #         for ax in axes[-1, :]:
    #             ax.set_xlabel(x_label)
    #         for row in axes[:-1, :]:
    #             for ax in row:
    #                 ax.set_xlabel('')
    # if sharey:
    #     # Set y label in the middle of the first column
    #     for ax in axes[:, 0]:
    #         ax.set_ylabel(y_label)
    #     # Remove y labels from other columns
    #     for col in axes[:, 1:]:
    #         for ax in col:
    #             ax.set_ylabel('')

    # Create a figure
    # projection=ccrs.PlateCarree()
    import matplotlib.gridspec as gridspec

    plt = _get_plt()
    subplot_kw = {}
    if projection is not None:
        subplot_kw['projection'] = projection

    fig = plt.figure(figsize=figsize)
    axes = []

    if layout_type == 'top_two_bottom_one':
        # Layout: Two subplots on top, one subplot below
        gs = gridspec.GridSpec(3, 2, figure=fig, height_ratios=[1, 1, 2], width_ratios=[1, 1])

        ax1 = fig.add_subplot(gs[0, 0], **subplot_kw)
        ax2 = fig.add_subplot(gs[0, 1], **subplot_kw)
        ax3 = fig.add_subplot(gs[1:, :], **subplot_kw)

        axes = [ax1, ax2, ax3]

    elif layout_type == 'one':
        gs = gridspec.GridSpec(1, 1, figure=fig, height_ratios=[1], width_ratios=[1])
        ax1 = fig.add_subplot(gs[0, 0], **subplot_kw)
        axes = [ax1]

    elif layout_type == 'two_by_two':
        # Layout: Two rows of two subplots each
        gs = gridspec.GridSpec(2, 2, figure=fig)
        ax1 = fig.add_subplot(gs[0, 0], **subplot_kw)
        ax2 = fig.add_subplot(gs[0, 1], **subplot_kw)
        ax3 = fig.add_subplot(gs[1, 0], **subplot_kw)
        ax4 = fig.add_subplot(gs[1, 1], **subplot_kw)
        axes = [ax1, ax2, ax3, ax4]

    elif layout_type == 'left_large_right_stacked':
        # Layout: One large subplot on the left, stacked subplots on the right
        gs = gridspec.GridSpec(2, 2, figure=fig, width_ratios=[2, 1])
        ax1 = fig.add_subplot(gs[:, 0], **subplot_kw)
        ax2 = fig.add_subplot(gs[0, 1], **subplot_kw)
        ax3 = fig.add_subplot(gs[1, 1], **subplot_kw)
        axes = [ax1, ax2, ax3]

    elif layout_type == 'left_stacked_right_large':
        # Layout: Stacked subplots on the left, one large subplot on the right
        gs = gridspec.GridSpec(2, 2, figure=fig, width_ratios=[1, 2])
        ax1 = fig.add_subplot(gs[0, 0], **subplot_kw)
        ax2 = fig.add_subplot(gs[1, 0], **subplot_kw)
        ax3 = fig.add_subplot(gs[:, 1], **subplot_kw)
        axes = [ax1, ax2, ax3]

    elif nrows:
        gs = gridspec.GridSpec(nrows, 1, figure=fig)
        for irow in range(nrows):
            ax = fig.add_subplot(gs[irow, 0], **subplot_kw)
            if irow == nrows - 1:
                ax.set_xlabel(x_label)
            axes.append(ax)
        if sharex:
            for irow in range(nrows):
                if irow < nrows - 1:
                    axes[irow].set_xticklabels([])
                    axes[irow].sharex(axes[0])

    elif ncols:
        gs = gridspec.GridSpec(1, ncols, figure=fig)
        for icol in range(ncols):
            ax = fig.add_subplot(gs[0, icol], **subplot_kw)
            if icol == ncols - 1:
                ax.set_ylabel(y_label)
            axes.append(ax)
        if sharey:
            for icol in range(ncols):
                if icol < ncols - 1:
                    axes[icol].set_yticklabels([])
                    axes[icol].sharey(axes[0])

    else:
        raise ValueError(
            "Invalid layout_type or None nrows. Please choose a valid layout type or nrows."
        )

    return fig, axes


def save_figure(fig, filename, dpi=300):
    """Save a Matplotlib figure as a PNG file with high resolution.

    Parameters
    ----------
    fig: matplotlib.figure.Figure
        The Matplotlib Figure object to save.
    filename: str
        The name of the file to save the figure to, including the .png extension.
    dpi: int, optional
        The resolution in dots per inch. Default is 300.
    """
    plt = _get_plt()
    # Save the figure with the specified filename and DPI
    fig.savefig(filename, dpi=dpi, bbox_inches='tight')
    plt.close(fig)


def diagdisp(x_data, y_data, ax, x_label, y_label):
    """Scatter plot with a diagonal, a linear regression line and R².

    Parameters
    ----------
    x_data, y_data : array-like
        Values to scatter against each other (NaNs are dropped).
    ax : matplotlib.axes.Axes
        Axes to draw on.
    x_label, y_label : str
        Axis labels.

    Returns
    -------
    matplotlib.axes.Axes or None
        `ax`, or None if `x_data`/`y_data` have no valid (non-NaN) points.
    """
    from scipy.stats import linregress

    plt = _get_plt()

    x = x_data.values.ravel()
    y = y_data.values.ravel()

    mask = ~np.isnan(x) & ~np.isnan(y)
    x = x[mask]
    y = y[mask]

    if (x.size == 0) or (y.size == 0):
        return None
    global_min = min(x.min(), y.min())
    global_max = max(x.max(), y.max())
    ax.set_xlim(global_min, global_max)
    ax.set_ylim(global_min, global_max)

    res = linregress(x, y)
    x_fit = np.linspace(global_min, global_max, 100)
    y_fit = res.slope * x_fit + res.intercept

    ax.scatter(x, y, color='#1f77b4', edgecolor='k', alpha=0.6, label='Colocated data', s=50)
    ax.plot(
        [global_min, global_max],
        [global_min, global_max],
        linestyle='--',
        color='gray',
        linewidth=2,
        label='x = y',
    )
    ax.plot(
        x_fit,
        y_fit,
        color='#2ca02c',
        linewidth=3,
        label=f'y = {res.slope:.2f}x + {res.intercept:.2f}',
    )

    stats_text = f'$R^2$ = {res.rvalue**2:.2f}'  #'\nσ = {res.stderr:.4f}'
    ax.text(
        0.98,
        0.05,
        stats_text,
        transform=plt.gca().transAxes,
        verticalalignment='bottom',
        horizontalalignment='right',
        fontsize=12,
        bbox=dict(boxstyle='round', facecolor='white', alpha=0.9),
    )
    ax.set_xlabel(x_label)
    ax.set_ylabel(y_label)
    ax.legend(loc='upper left', fontsize=11, frameon=True, fancybox=True)
    ax.set_aspect('equal', adjustable='box')
    # plt.tight_layout()
    return ax


def shadow_line(x, y, ax, label=None, color='k'):
    """Plot a shadow line."""
    ax.plot(x, y - 0.2, color='gray', linewidth=3, alpha=0.3)
    ax.plot(x, y, label=label, color=color, linewidth=2)


def determine_figsize(
    dataset, lon_name: str = "x_vmax_contour", lat_name: str = "y_vmax_contour"
) -> list[int]:
    """
    Determine figsize from longitude and latitude arrays.

    Parameters
    ----------
    dataset : xarray.dataset
        Dataset containing the latitude and longitude arrays
    lon_name : str
        Longitude variable name in dataset
    lat_name : str
        Latitude variable name in dataset

    Returns
    -------
    List[int]
        List of figure sizes along longitude and latitude axis.
        Typically expressed in inches and used as 'figsize' option in matplotlib.pyplot.figure

    Raises
    ------
    ArmoorError
        If the area is null (empty array or only NaN, or all values of an array are the same)
    """
    lons = [np.nanmin(dataset[lon_name].values), np.nanmax(dataset[lon_name].values)]
    lats = [np.nanmin(dataset[lat_name].values), np.nanmax(dataset[lat_name].values)]

    dx = lons[1] - lons[0]
    dy = lats[1] - lats[0]

    if np.isnan(dx) or np.isnan(dy) or dx == 0 or dy == 0:
        raise ArmoorError("Area is null (either NaN or zero).")

    else:
        if dx >= dy:
            resX = 18
            resY = int((18 * dy / dx)) + 1
        else:
            resY = 18
            resX = int((18 * dx / dy)) + 1
        return resX, resY


def get_map_aspect_ratio(da):
    dlat = float(da.lat.max() - da.lat.min())
    dlon = float(da.lon.max() - da.lon.min())

    # Prevent from division by zero
    if not np.isfinite(dlat) or not np.isfinite(dlon) or dlon <= 0:
        return 1.0

    return 1.5 * dlat / dlon


def get_intuitive_bins(data, nbins_max: int = 10) -> np.ndarray:
    """
    Function to define intuitive bins for histograms.

    Parameters
    ----------
    data : list or array
        Data on which the histogram will be computed
    nbins_max : int
        Maximum number of admitted bins

    Returns
    -------
    np.ndarray
        Edges of the bins computed as optimal (human most readable) for the histogram

    """
    # Make sure data is not a list
    data = np.asarray(data)
    data_min, data_max = np.nanmin(data), np.nanmax(data)
    if data_min == data_max:  # all values are the same in array, or single non-NaN value
        return np.asarray([data_min,data_min+0.1*data_min])
    elif all([np.isnan(data_min), np.isnan(data_max)]):
        raise ArmoorError("Array is only made of NaN. Can't plot this histogram.")
    else:
        data_range = data_max - data_min

        # Determine order of magnitude of data values
        magnitude = 10 ** (np.floor(np.log10(data_range / nbins_max)))
        candidates = np.array([1, 2, 5, 10, 20, 25, 50, 100])

        steps = candidates * magnitude

        # Choose the step that gives the closest number of bins regarding nbins_max
        nbins_estimates = data_range / steps
        best_idx = np.argmin(np.abs(nbins_estimates - nbins_max))
        step = steps[best_idx]

        # Adjust the bin limits so they are intuitive, round-ish
        min_bin = np.floor(data_min / step) * step
        max_bin = np.ceil(data_max / step) * step

        return np.arange(min_bin, max_bin + step, step)
    
    
def get_x_label_units(ds, var: str) -> str:
    """
    If a variable from a dataset has units defined in its attributes, 
    they are implemented in xlabel.

    Parameters
    ----------
    ds : xarray.Dataset
        Dataset with `var` in it
    var : str
        Variable name

    Returns
    -------
    xlabel : str
        Label to use for xaxis (typically in Matplotlib `Axes.set_xlabel`)

    """
    xlabel = var
    if any(k in ds[var].attrs for k in ['unit', 'units']):
        k = next((k for k in ['unit', 'units'] if k in ds[var].attrs.keys()), None)
        xlabel += f" [{ds[var].attrs[k]}]"
        del k
    return xlabel
