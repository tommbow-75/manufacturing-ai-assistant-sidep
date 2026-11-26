"""Spec for the feature step of the model Pipeline: raw readings in, features out (D15, D19, ADR-008).

Expected values are worked out by hand from the formulas in docs/ai4i-data-guide.html
section 6, not with the code under test:
  temp_diff_k   = process_temp_k - air_temp_k
  power_w       = torque_nm * rotational_speed_rpm * 2*pi / 60
  strain_min_nm = tool_wear_min * torque_nm
"""

import joblib
import pandas as pd
import pytest

from ml.features import FEATURE_NAMES, FeatureBuilder

# Two real AI4I rows, with the same column names as sensor_readings.
UDI_1 = {
    "quality_type": "M", "air_temp_k": 298.1, "process_temp_k": 308.6,
    "rotational_speed_rpm": 1551, "torque_nm": 42.8, "tool_wear_min": 0,
}
UDI_78 = {
    "quality_type": "L", "air_temp_k": 298.8, "process_temp_k": 308.9,
    "rotational_speed_rpm": 1455, "torque_nm": 41.3, "tool_wear_min": 208,
}
# Columns a caller may send along (a full sensor_readings row). None of them may reach the model.
NOT_FEATURES = {
    "udi": 1, "product_id": "M14860", "machine_id": 3, "reading_ts": "2026-01-01 08:00:00",
    "machine_failure": 1, "twf": 1, "hdf": 1, "pwf": 1, "osf": 1, "rnf": 1,
}


def features(*rows):
    return FeatureBuilder().fit_transform(pd.DataFrame(list(rows)))


def test_output_has_the_fixed_feature_columns_in_order():
    assert list(features(UDI_1).columns) == [
        "air_temp_k", "process_temp_k", "rotational_speed_rpm", "torque_nm", "tool_wear_min",
        "temp_diff_k", "power_w", "strain_min_nm",
        "quality_type_L", "quality_type_M", "quality_type_H",
    ]
    assert list(FEATURE_NAMES) == list(features(UDI_1).columns)


def test_derived_features_match_hand_calculation():
    out = features(UDI_1, UDI_78)

    # udi 1: 308.6 - 298.1 = 10.5 K; 42.8 * 1551 = 66,382.8 -> * 2pi/60 = 6,951.59 W; wear 0 -> 0
    assert out.loc[0, "temp_diff_k"] == pytest.approx(10.5)
    assert out.loc[0, "power_w"] == pytest.approx(6951.59, abs=0.01)
    assert out.loc[0, "strain_min_nm"] == pytest.approx(0.0)
    # udi 78: 308.9 - 298.8 = 10.1 K; 41.3 * 1455 = 60,091.5 -> 6,292.77 W; 208 * 41.3 = 8,590.4
    assert out.loc[1, "temp_diff_k"] == pytest.approx(10.1)
    assert out.loc[1, "power_w"] == pytest.approx(6292.77, abs=0.01)
    assert out.loc[1, "strain_min_nm"] == pytest.approx(8590.4)


def test_raw_readings_pass_through_unchanged():
    out = features(UDI_1)

    assert out.loc[0, ["air_temp_k", "process_temp_k", "rotational_speed_rpm", "torque_nm", "tool_wear_min"]].tolist() == [
        298.1, 308.6, 1551, 42.8, 0,
    ]


def test_quality_type_becomes_three_0_1_columns_even_when_only_one_type_is_present():
    only_l = features(UDI_78, UDI_78)

    assert only_l[["quality_type_L", "quality_type_M", "quality_type_H"]].values.tolist() == [[1, 0, 0], [1, 0, 0]]
    assert features({**UDI_1, "quality_type": "H"})[["quality_type_L", "quality_type_M", "quality_type_H"]].values.tolist() == [[0, 0, 1]]
    assert features(UDI_1)[["quality_type_L", "quality_type_M", "quality_type_H"]].values.tolist() == [[0, 1, 0]]


def test_the_same_raw_input_always_gives_the_same_features():
    first = features(UDI_1)

    assert features(UDI_1).equals(first)  # again
    assert FeatureBuilder().fit(pd.DataFrame([UDI_78] * 50)).transform(pd.DataFrame([UDI_1])).equals(first)  # fitted on other data
    in_a_batch = features(UDI_78, UDI_1, UDI_78)
    assert in_a_batch.iloc[[1]].reset_index(drop=True).equals(first)  # alone or in a batch: no row depends on the others


def test_extra_columns_are_ignored():
    with_extras = features({**UDI_1, **NOT_FEATURES})

    assert with_extras.equals(features(UDI_1))
    assert not set(NOT_FEATURES) & set(with_extras.columns)


def test_survives_a_joblib_round_trip(tmp_path):
    path = tmp_path / "features.joblib"
    joblib.dump(FeatureBuilder(), path)

    assert joblib.load(path).transform(pd.DataFrame([UDI_1, UDI_78])).equals(features(UDI_1, UDI_78))


def test_missing_raw_column_is_named_in_the_error():
    row = {k: v for k, v in UDI_1.items() if k not in ("torque_nm", "quality_type")}

    with pytest.raises(ValueError, match="missing.*quality_type.*torque_nm"):
        features(row)


def test_unknown_quality_type_is_rejected():
    with pytest.raises(ValueError, match="quality_type.*'X'"):
        features({**UDI_1, "quality_type": "X"})


def test_raw_only_variant_drops_the_derived_features():
    # D15-B control: the same raw readings, without temp_diff_k, power_w, strain_min_nm.
    out = FeatureBuilder(derived=False).fit_transform(pd.DataFrame([UDI_1, UDI_78]))

    assert list(out.columns) == [
        "air_temp_k", "process_temp_k", "rotational_speed_rpm", "torque_nm", "tool_wear_min",
        "quality_type_L", "quality_type_M", "quality_type_H",
    ]
    assert list(FeatureBuilder(derived=False).get_feature_names_out()) == list(out.columns)
    assert out.loc[1].tolist() == [298.8, 308.9, 1455, 41.3, 208, 1, 0, 0]


def test_derived_features_are_on_by_default():
    assert FeatureBuilder().derived is True
    assert list(FeatureBuilder().get_feature_names_out()) == list(FEATURE_NAMES)


def test_a_feature_step_saved_before_the_derived_switch_still_loads(tmp_path):
    # Ticket 05 models were pickled when FeatureBuilder had no `derived` attribute.
    old = FeatureBuilder()
    del old.derived
    path = tmp_path / "old.joblib"
    joblib.dump(old, path)

    assert joblib.load(path).transform(pd.DataFrame([UDI_1])).equals(features(UDI_1))


def test_power_w_is_torque_times_angular_speed():
    from ml.features import power_w

    # 40 Nm at 1,500 rpm: 1,500 / 60 = 25 rev/s = 50*pi rad/s; 40 * 50*pi = 2,000*pi = 6,283.185 W
    assert power_w(40.0, 1500) == pytest.approx(6283.185, abs=1e-3)
    # works element-wise on columns: 10 Nm at 600 rpm = 10 * 20*pi = 200*pi = 628.319 W
    out = power_w(pd.Series([40.0, 10.0]), pd.Series([1500, 600]))
    assert list(out) == pytest.approx([6283.185, 628.319], abs=1e-3)
