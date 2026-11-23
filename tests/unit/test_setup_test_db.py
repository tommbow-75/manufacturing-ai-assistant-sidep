import pytest

from scripts.setup_test_db import setup_test_database

FULL_ENV = {
    "MYSQL_HOST": "127.0.0.1",
    "MYSQL_USER": "etl_user",
    "MYSQL_PASSWORD": "fake",
    "MYSQL_DATABASE": "factory",
    "MYSQL_TEST_DATABASE": "factory_test",
    "MYSQL_ROOT_PASSWORD": "fake-root",
}

# These guards run before any connection is opened, so no MySQL is needed.


def test_refuses_to_drop_the_production_database():
    env = {**FULL_ENV, "MYSQL_TEST_DATABASE": FULL_ENV["MYSQL_DATABASE"]}
    with pytest.raises(ValueError, match="must differ"):
        setup_test_database(env)


@pytest.mark.parametrize("bad_name", ["factory-test", "x`; DROP DATABASE factory; --"])
def test_rejects_unsafe_database_names(bad_name):
    with pytest.raises(ValueError, match="letters, digits"):
        setup_test_database({**FULL_ENV, "MYSQL_TEST_DATABASE": bad_name})
