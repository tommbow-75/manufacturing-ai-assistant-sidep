import pytest

from common.config import MissingSettingError, load_mysql_root_settings, load_mysql_settings

FULL_ENV = {
    "MYSQL_HOST": "db.example",
    "MYSQL_PORT": "3307",
    "MYSQL_USER": "etl_user",
    "MYSQL_PASSWORD": "fake-password",
    "MYSQL_DATABASE": "factory",
    "MYSQL_TEST_DATABASE": "factory_test",
    "MYSQL_ROOT_PASSWORD": "fake-root",
}


def env_without(*names):
    return {k: v for k, v in FULL_ENV.items() if k not in names}


def test_loads_all_values():
    s = load_mysql_settings(FULL_ENV)
    assert (s.host, s.port, s.user, s.password, s.database) == (
        "db.example", 3307, "etl_user", "fake-password", "factory",
    )


def test_test_flag_switches_to_test_database():
    assert load_mysql_settings(FULL_ENV, test=True).database == "factory_test"


def test_error_names_every_missing_variable():
    with pytest.raises(MissingSettingError) as exc_info:
        load_mysql_settings(env_without("MYSQL_USER", "MYSQL_PASSWORD"))
    assert exc_info.value.names == ["MYSQL_USER", "MYSQL_PASSWORD"]
    assert "MYSQL_USER" in str(exc_info.value) and "MYSQL_PASSWORD" in str(exc_info.value)


def test_blank_value_counts_as_missing():
    with pytest.raises(MissingSettingError) as exc_info:
        load_mysql_settings({**FULL_ENV, "MYSQL_PASSWORD": "   "})
    assert exc_info.value.names == ["MYSQL_PASSWORD"]


def test_password_has_no_default():
    # No fallback value anywhere: an absent password is always an error.
    with pytest.raises(MissingSettingError):
        load_mysql_settings(env_without("MYSQL_PASSWORD"))
    with pytest.raises(MissingSettingError):
        load_mysql_root_settings(env_without("MYSQL_ROOT_PASSWORD"))


def test_port_defaults_to_3306():
    assert load_mysql_settings(env_without("MYSQL_PORT")).port == 3306


@pytest.mark.parametrize("bad_port", ["abc", "0", "70000"])
def test_invalid_port_is_rejected(bad_port):
    with pytest.raises(ValueError, match="MYSQL_PORT"):
        load_mysql_settings({**FULL_ENV, "MYSQL_PORT": bad_port})


def test_password_is_hidden_from_repr():
    assert "fake-password" not in repr(load_mysql_settings(FULL_ENV))


def test_root_settings_have_no_database():
    s = load_mysql_root_settings(FULL_ENV)
    assert (s.user, s.password, s.database) == ("root", "fake-root", None)


# --- prediction API settings (ticket 07) ---------------------------------------------


def test_api_settings_default_to_the_models_folder_and_1000_readings_per_request():
    from pathlib import Path

    from common.config import load_api_settings

    s = load_api_settings({})
    assert (s.model_dir, s.max_batch_size) == (Path("models"), 1000)


def test_api_settings_read_model_dir_and_batch_limit_from_the_environment():
    from pathlib import Path

    from common.config import load_api_settings

    s = load_api_settings({"MODEL_DIR": "/srv/models", "PREDICT_MAX_BATCH": "50"})
    assert (s.model_dir, s.max_batch_size) == (Path("/srv/models"), 50)


@pytest.mark.parametrize("bad", ["0", "-5", "ten", "2.5"])
def test_api_batch_limit_must_be_a_positive_integer(bad):
    from common.config import load_api_settings

    with pytest.raises(ValueError, match="PREDICT_MAX_BATCH"):
        load_api_settings({"PREDICT_MAX_BATCH": bad})
