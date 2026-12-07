"""db/init/03_readonly_user.sh creates the read-only account in the MySQL container (shell,
so it cannot import Python). Its table list must stay the guard's whitelist."""

import re
from pathlib import Path

from mcp_server.sql_guard import ALLOWED_TABLES

SCRIPT = Path(__file__).resolve().parents[2] / "db" / "init" / "03_readonly_user.sh"


def test_the_init_script_grants_select_on_exactly_the_whitelisted_tables():
    text = SCRIPT.read_text(encoding="utf-8")
    match = re.search(r'^READONLY_TABLES="([^"]*)"', text, flags=re.MULTILINE)

    assert match, "READONLY_TABLES=\"...\" not found in the script"
    assert tuple(match.group(1).split()) == ALLOWED_TABLES


def test_the_init_script_reads_the_account_from_the_environment_only():
    text = SCRIPT.read_text(encoding="utf-8")

    assert "$MYSQL_READONLY_USER" in text or "${MYSQL_READONLY_USER" in text
    assert "$MYSQL_READONLY_PASSWORD" in text or "${MYSQL_READONLY_PASSWORD" in text
