"""Unit tests for armoor.plot."""

import xarray as xr

from armoor.plot import format_two_times, get_output_vminmax, get_x_label_units


def test_returns_title_and_suffix(self):
    title, suffix = format_two_times("[2020-01-01T00:00:00_2020-01-31T00:00:00[", attr="trange")
    assert title == "[ 2020-01-01T00:00 - 2020-01-31T00:00 ["
    assert suffix == "_trange_2020-01-01T00-00_2020-01-31T00-00"
    
def test_get_x_label_units(self):
    ds = xr.Dataset(
        data_vars={
            "var1": ("dim", [1], {'units':'unit1'}),
            "var2": ("dim", [1], {'unit':'unit2'}),
            "var3": ("dim", [1], {'toto':'unit3'}),
            }
        )
    assert get_x_label_units(ds, 'var1') == 'var1 [unit1]'
    assert get_x_label_units(ds, 'var2') == 'var2 [unit2]'
    assert get_x_label_units(ds, 'var3') == 'var3'


class TestGetOutputVminmax:
    """Regression tests for the CI crash: cfg_outputs is keyed by the
    user-chosen config *section* name, not by otype -- output (from
    ncins/zarr_outputs, always an otype string) must be matched against
    each section's `otype` field, not used to index cfg_outputs directly.

    Real-world trigger (comp_argo.cfg, GitLab CI):
        [outputs]
            [[global_dispersion]]
            otype = diagdisp_glob
    `main_plot` looks up otype "diagdisp_glob"; the old
    `cfg_outputs[output]` raised KeyError since "diagdisp_glob" is not a
    top-level key of cfg_outputs -- "global_dispersion" is.
    """

    def test_section_name_differs_from_otype(self):
        cfg_outputs = {
            "fmt": "png",
            "global_dispersion": {"otype": "diagdisp_glob", "vminmax": {"ptemp": (5.0, 30.0)}},
            "dispersion": {"otype": "diagdisp_sel"},
        }
        assert get_output_vminmax(cfg_outputs, "diagdisp_glob") == {"ptemp": (5.0, 30.0)}

    def test_section_without_vminmax_returns_none(self):
        cfg_outputs = {
            "dispersion": {"otype": "diagdisp_sel"},
        }
        assert get_output_vminmax(cfg_outputs, "diagdisp_sel") is None

    def test_otype_not_found_returns_none_instead_of_raising(self):
        cfg_outputs = {
            "dispersion": {"otype": "diagdisp_sel"},
        }
        assert get_output_vminmax(cfg_outputs, "maps") is None

    def test_fmt_key_with_string_value_is_skipped(self):
        """cfg_outputs also holds a plain 'fmt' string alongside section
        dicts -- must not crash trying to call .get('otype') on it."""
        cfg_outputs = {"fmt": "png,zarr"}
        assert get_output_vminmax(cfg_outputs, "maps") is None

    def test_no_cfg_outputs_returns_none(self):
        assert get_output_vminmax(None, "maps") is None

    def test_section_name_matching_otype_still_works(self):
        """The coincidental case (section name == otype) must keep working."""
        cfg_outputs = {"maps": {"otype": "maps", "vminmax": {"sal": (0.0, 40.0)}}}
        assert get_output_vminmax(cfg_outputs, "maps") == {"sal": (0.0, 40.0)}
