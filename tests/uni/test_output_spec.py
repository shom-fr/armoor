"""Unit tests for armoor.output_spec"""

import pytest

from armoor.comp.comparison import Comparison, get_comparison
from armoor.data.datatype import DataType
from armoor.output_spec import OutputSpec


class TestOutputSpec:
    def test_normalizes_sequences_to_tuples(self):
        spec = OutputSpec(split_by=["time", "z"], stats_over="time")
        assert spec.split_by == ("time", "z")
        assert spec.stats_over == ("time",)

    def test_unknown_parameter_is_refused(self):
        with pytest.raises(TypeError):
            OutputSpec(sort=["time"])

    def test_unknown_split_dim_is_refused(self):
        with pytest.raises(ValueError, match="split"):
            OutputSpec(split_by=("member",))

    def test_unknown_concat_dim_is_refused(self):
        with pytest.raises(ValueError, match="concatenate"):
            OutputSpec(concat_along=("member",))

    def test_obs_concat_is_exclusive(self):
        with pytest.raises(ValueError, match="obs"):
            OutputSpec(concat_along=("obs", "time"))

    def test_flags_must_be_bools(self):
        with pytest.raises(TypeError, match="save_combined"):
            OutputSpec(save_combined="merge")

    def test_is_hashable(self):
        spec = OutputSpec(requires={"time": ["trange_seq"]})
        assert hash(spec) == hash(OutputSpec(requires={"time": ("trange_seq",)}))

    def test_check_mparams(self):
        spec = OutputSpec(
            requires={"time": ("trange_seq",), "vertical": ("vlevel", "vrange")},
            conflicts={"vertical": ("vlevel",)},
        )
        assert spec.check_mparams({"trange_seq": 1, "vrange": 2}) is None
        assert "missing time" in spec.check_mparams({"vrange": 2})
        assert "conflicting vertical" in spec.check_mparams({"trange_seq": 1, "vlevel": 2})

    def test_data_key_ignores_metazone_constraints(self):
        spec0 = OutputSpec(split_by=("time",), requires={"time": ("trange_seq",)})
        spec1 = OutputSpec(split_by=("time",), conflicts={"vertical": ("vlevel",)})
        assert spec0.data_key() == spec1.data_key()
        assert spec0.data_key() != OutputSpec(split_by=("z",)).data_key()


class TestFormerFormatIsRefused:
    def test_comparison_with_dict_is_refused(self):
        with pytest.raises(TypeError, match="OutputSpec"):

            class CompBad(Comparison):
                outputs_params = {"maps": {"sort": ["time"]}}

    def test_data_type_with_dict_is_refused(self):
        with pytest.raises(TypeError, match="OutputSpec"):

            class DataBad(DataType):
                outputs_params = {"maps": {"sort": ["time"]}}

    def test_drifter_preproc_is_not_an_output(self):
        assert "preproc" not in get_comparison("comp_drifter").outputs_params
