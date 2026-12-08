from pathlib import Path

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


# --- prediction log and drift settings (ticket 08) -----------------------------------


def test_api_settings_log_predictions_to_the_application_database_when_it_is_configured():
    from common.config import load_api_settings

    s = load_api_settings(FULL_ENV)
    assert s.prediction_log_db == load_mysql_settings(FULL_ENV)


def test_without_database_settings_the_api_still_loads_and_does_not_log():
    from common.config import load_api_settings

    assert load_api_settings({"MYSQL_HOST": "127.0.0.1"}).prediction_log_db is None


def test_drift_window_defaults_to_500_predictions_and_needs_200():
    from common.config import load_api_settings

    s = load_api_settings({})
    assert (s.drift_window, s.drift_min_samples) == (500, 200)


def test_drift_window_and_minimum_come_from_the_environment():
    from common.config import load_api_settings

    s = load_api_settings({"DRIFT_WINDOW": "1000", "DRIFT_MIN_SAMPLES": "300"})
    assert (s.drift_window, s.drift_min_samples) == (1000, 300)


@pytest.mark.parametrize("env, name", [
    ({"DRIFT_WINDOW": "0"}, "DRIFT_WINDOW"),
    ({"DRIFT_WINDOW": "many"}, "DRIFT_WINDOW"),
    ({"DRIFT_MIN_SAMPLES": "-1"}, "DRIFT_MIN_SAMPLES"),
    ({"DRIFT_WINDOW": "100", "DRIFT_MIN_SAMPLES": "200"}, "DRIFT_MIN_SAMPLES"),  # could never be reached
])
def test_bad_drift_settings_are_refused_with_the_variable_name(env, name):
    from common.config import load_api_settings

    with pytest.raises(ValueError, match=name):
        load_api_settings(env)


# --- monitoring dashboard settings (ticket 09) ---------------------------------------


def test_dashboard_settings_default_to_the_local_api_and_a_five_minute_risk_cache():
    from common.config import load_dashboard_settings

    s = load_dashboard_settings({})
    assert (s.api_url, s.risk_cache_ttl_s, s.db) == ("http://127.0.0.1:8000", 300, None)


def test_dashboard_settings_come_from_the_environment():
    from common.config import load_dashboard_settings

    s = load_dashboard_settings({**FULL_ENV, "API_URL": "http://api:8000/", "DASHBOARD_RISK_TTL_S": "60"})
    assert (s.api_url, s.risk_cache_ttl_s) == ("http://api:8000", 60)  # no trailing slash
    assert s.db == load_mysql_settings(FULL_ENV)


@pytest.mark.parametrize("bad", ["0", "soon", "-1"])
def test_dashboard_cache_ttl_must_be_a_positive_integer(bad):
    from common.config import load_dashboard_settings

    with pytest.raises(ValueError, match="DASHBOARD_RISK_TTL_S"):
        load_dashboard_settings({"DASHBOARD_RISK_TTL_S": bad})


# --- SOP retrieval settings (ticket 11) ------------------------------------------------


def test_rag_settings_default_to_local_qdrant_and_granite_278m_through_local_ollama():
    from common.config import load_rag_settings

    s = load_rag_settings({})
    assert (s.qdrant_url, s.embedding_provider, s.embedding_model, s.ollama_base_url) == (
        "http://127.0.0.1:6333", "ollama", "granite-embedding:278m", "http://127.0.0.1:11434")


def test_rag_settings_come_from_the_environment():
    from common.config import load_rag_settings

    s = load_rag_settings({"QDRANT_URL": "http://qdrant:6333/", "EMBEDDING_PROVIDER": "Fake",
                           "EMBEDDING_MODEL": "other-embed:1b", "OLLAMA_BASE_URL": "http://ollama:11434/"})
    assert (s.qdrant_url, s.embedding_provider, s.embedding_model, s.ollama_base_url) == (
        "http://qdrant:6333", "fake", "other-embed:1b", "http://ollama:11434")


def test_unknown_embedding_provider_is_refused_with_the_allowed_values():
    from common.config import load_rag_settings

    with pytest.raises(ValueError, match="EMBEDDING_PROVIDER must be one of ollama, fake, got 'voyage'"):
        load_rag_settings({"EMBEDDING_PROVIDER": "voyage"})


# --- search_sop minimum score (ticket 12 calibrates it, ticket 15 uses it) ------------------


def test_sop_min_score_is_unset_until_the_owner_fills_it_in():
    from common.config import load_rag_settings

    assert load_rag_settings({}).sop_min_score is None
    assert load_rag_settings({"SOP_MIN_SCORE": "  "}).sop_min_score is None


def test_sop_min_score_is_read_as_a_cosine_score():
    from common.config import load_rag_settings

    assert load_rag_settings({"SOP_MIN_SCORE": "0.62"}).sop_min_score == 0.62
    assert load_rag_settings({"SOP_MIN_SCORE": "-0.1"}).sop_min_score == -0.1


@pytest.mark.parametrize("bad", ["abc", "1.5", "-2", "nan"])
def test_sop_min_score_outside_the_cosine_range_is_refused(bad):
    from common.config import load_rag_settings

    with pytest.raises(ValueError, match="SOP_MIN_SCORE must be a number between -1 and 1"):
        load_rag_settings({"SOP_MIN_SCORE": bad})


# --- MCP server settings (ticket 13) ----------------------------------------------------

READONLY_ENV = {**FULL_ENV, "MYSQL_READONLY_USER": "mcp_readonly", "MYSQL_READONLY_PASSWORD": "fake-ro"}


def test_readonly_settings_use_the_readonly_account_on_the_application_database():
    from common.config import load_mysql_readonly_settings

    s = load_mysql_readonly_settings(READONLY_ENV)
    assert (s.host, s.port, s.user, s.password, s.database) == (
        "db.example", 3307, "mcp_readonly", "fake-ro", "factory",
    )
    assert load_mysql_readonly_settings(READONLY_ENV, test=True).database == "factory_test"


def test_readonly_settings_never_fall_back_to_the_application_account():
    from common.config import load_mysql_readonly_settings

    with pytest.raises(MissingSettingError) as exc:
        load_mysql_readonly_settings(FULL_ENV)
    assert exc.value.names == ["MYSQL_READONLY_USER", "MYSQL_READONLY_PASSWORD"]


REPO_ROOT = Path(__file__).resolve().parents[2]


def test_mcp_settings_log_to_the_project_logs_folder_by_default():
    from common.config import load_mcp_settings

    s = load_mcp_settings(READONLY_ENV)
    assert s.readonly_db.user == "mcp_readonly"
    assert s.unavailable_reason is None
    assert s.log_dir == REPO_ROOT / "logs"


def test_mcp_settings_resolve_a_relative_log_dir_against_the_project_root(tmp_path):
    # Claude Desktop may start the server from any working directory.
    from common.config import load_mcp_settings

    assert load_mcp_settings({"MCP_LOG_DIR": "var/log"}).log_dir == REPO_ROOT / "var" / "log"
    assert load_mcp_settings({"MCP_LOG_DIR": str(tmp_path)}).log_dir == tmp_path


def test_mcp_settings_without_the_readonly_account_keep_the_reason_instead_of_failing():
    # The server must still start under Claude Desktop, and the tool then explains what is missing.
    from common.config import load_mcp_settings

    s = load_mcp_settings(FULL_ENV)
    assert s.readonly_db is None
    assert "MYSQL_READONLY_USER" in s.unavailable_reason
    assert "MYSQL_READONLY_PASSWORD" in s.unavailable_reason


def test_mcp_settings_find_the_prediction_api_like_the_dashboard():
    from common.config import load_mcp_settings

    assert load_mcp_settings({}).api_url == "http://127.0.0.1:8000"
    assert load_mcp_settings({"API_URL": " http://api:8000/ "}).api_url == "http://api:8000"


def test_mcp_settings_carry_the_sop_search_settings_or_why_they_are_invalid():
    from common.config import load_mcp_settings

    s = load_mcp_settings({"SOP_MIN_SCORE": "0.62", "EMBEDDING_PROVIDER": "fake"})
    assert (s.rag.sop_min_score, s.rag.embedding_provider, s.rag_unavailable_reason) == (0.62, "fake", None)

    bad = load_mcp_settings({"SOP_MIN_SCORE": "high"})  # the server still starts; search_sop explains
    assert bad.rag is None and "SOP_MIN_SCORE" in bad.rag_unavailable_reason


def test_sop_chunking_defaults_to_fixed_and_must_be_a_known_method():
    from common.config import CHUNKING_METHODS, load_rag_settings
    from rag.chunking import CHUNKERS

    assert set(CHUNKING_METHODS) == set(CHUNKERS)  # config cannot import rag: kept in step here
    assert load_rag_settings({}).sop_chunking == "fixed"
    assert load_rag_settings({"SOP_CHUNKING": " Heading "}).sop_chunking == "heading"
    with pytest.raises(ValueError, match="SOP_CHUNKING must be one of fixed, heading, got 'paragraph'"):
        load_rag_settings({"SOP_CHUNKING": "paragraph"})
