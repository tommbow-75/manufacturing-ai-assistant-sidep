"""The auto-skip rules in conftest.py, checked by running pytest on a tiny suite."""

from pathlib import Path

import pytest

CONFTEST = (Path(__file__).resolve().parent.parent / "conftest.py").read_text(encoding="utf-8")
SAMPLE_TESTS = """
import pytest

@pytest.mark.integration
def test_needs_mysql():
    pass

@pytest.mark.ollama
def test_needs_ollama():
    pass

@pytest.mark.claude
def test_needs_claude():
    pass

def test_plain():
    pass
"""

UNREACHABLE_MYSQL = {
    "MYSQL_HOST": "127.0.0.1",
    "MYSQL_PORT": "1",  # nothing listens here
    "MYSQL_USER": "nobody",
    "MYSQL_PASSWORD": "fake",
    "MYSQL_TEST_DATABASE": "factory_test",
}


@pytest.fixture
def sample_suite(pytester, monkeypatch):
    for name, value in UNREACHABLE_MYSQL.items():
        monkeypatch.setenv(name, value)
    # Empty, not deleted: load_dotenv() never overrides a variable that is set,
    # so a real .env on the owner's machine cannot switch these back on.
    for name in ("REQUIRE_INTEGRATION", "OLLAMA_BASE_URL", "ANTHROPIC_API_KEY"):
        monkeypatch.setenv(name, "")
    pytester.makeconftest(CONFTEST)
    pytester.makeini("[pytest]\nmarkers =\n    integration\n    ollama\n    claude\n")
    pytester.makepyfile(SAMPLE_TESTS)
    return pytester


def test_service_tests_are_skipped_with_a_reason(sample_suite):
    result = sample_suite.runpytest("-ra")
    result.assert_outcomes(passed=1, skipped=3)
    result.stdout.fnmatch_lines([
        "*MySQL not available*",
        "*OLLAMA_BASE_URL is not set*",
        "*ANTHROPIC_API_KEY is not set*",
    ])


def test_require_integration_turns_the_skip_into_an_error(sample_suite, monkeypatch):
    monkeypatch.setenv("REQUIRE_INTEGRATION", "1")
    result = sample_suite.runpytest()
    assert result.ret == pytest.ExitCode.USAGE_ERROR
    result.stderr.fnmatch_lines(["*REQUIRE_INTEGRATION=1 but MySQL is not available*"])
