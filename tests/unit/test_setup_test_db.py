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


# The test database gets every db/init/*.sql file, in the order the MySQL container runs
# them on first start (file name order), so it always matches a fresh production database.


def test_schema_files_are_every_sql_file_of_the_folder_in_name_order(tmp_path):
    from scripts.setup_test_db import schema_files

    for name in ("10_later.sql", "02_prediction_logs.sql", "01_schema.sql", "README.md"):
        (tmp_path / name).write_text("-- x", encoding="utf-8")

    assert [p.name for p in schema_files(tmp_path)] == ["01_schema.sql", "02_prediction_logs.sql", "10_later.sql"]


def test_the_real_init_folder_starts_with_the_base_schema_and_adds_prediction_logs():
    from scripts.setup_test_db import schema_files

    assert [p.name for p in schema_files()][:2] == ["01_schema.sql", "02_prediction_logs.sql"]
