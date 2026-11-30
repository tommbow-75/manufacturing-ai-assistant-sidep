#!/bin/sh
# Read-only account for the MCP tool query_sql (D31, ADR-011, ticket 13): SELECT on the
# four whitelisted tables of MYSQL_DATABASE, nothing else. etl_rejects is left out on
# purpose (raw_line is the source file's text, verbatim).
#
# Runs automatically after 01_schema.sql and 02_prediction_logs.sql when the MySQL data
# volume is empty (the official image runs *.sh files of /docker-entrypoint-initdb.d too).
# On a database that already has data, apply it once without losing anything:
#   docker compose up -d      # re-creates the mysql container so it gets the two variables
#   docker compose exec -T mysql sh /docker-entrypoint-initdb.d/03_readonly_user.sh
# Running it again only resets the password and repeats the grants.
#
# Reads MYSQL_READONLY_USER and MYSQL_READONLY_PASSWORD (docker-compose.yml passes them
# from .env); the password is never written into a file of this repository.
# Keep READONLY_TABLES equal to ALLOWED_TABLES in mcp_server/sql_guard.py (a unit test checks).

READONLY_TABLES="sensor_readings machines etl_runs prediction_logs"

readonly_user_setup() {
    ro_user="${MYSQL_READONLY_USER:-}"
    ro_password="${MYSQL_READONLY_PASSWORD:-}"
    ro_database="${MYSQL_DATABASE:-}"
    if [ -z "$ro_user" ] || [ -z "$ro_password" ] || [ -z "$ro_database" ]; then
        echo "03_readonly_user.sh: MYSQL_READONLY_USER, MYSQL_READONLY_PASSWORD and MYSQL_DATABASE must be set (see .env.example)" >&2
        return 1
    fi
    case "$ro_user$ro_database" in
        *[!A-Za-z0-9_]*)
            echo "03_readonly_user.sh: MYSQL_READONLY_USER and MYSQL_DATABASE may only contain letters, digits and _" >&2
            return 1 ;;
    esac
    # Quote the password as a MySQL string literal: backslashes first, then single quotes.
    ro_password_sql=$(printf '%s' "$ro_password" | sed -e 's/\\/\\\\/g' -e "s/'/''/g")
    ro_sql="CREATE USER IF NOT EXISTS '$ro_user'@'%' IDENTIFIED BY '$ro_password_sql';
ALTER USER '$ro_user'@'%' IDENTIFIED BY '$ro_password_sql';"
    for ro_table in $READONLY_TABLES; do
        ro_sql="$ro_sql
GRANT SELECT ON \`$ro_database\`.\`$ro_table\` TO '$ro_user'@'%';"
    done
    # The password travels in MYSQL_PWD, not on the command line (visible in ps).
    printf '%s\n' "$ro_sql" | MYSQL_PWD="$MYSQL_ROOT_PASSWORD" mysql --protocol=socket -hlocalhost -uroot || return 1
    echo "03_readonly_user.sh: '$ro_user' may SELECT from $READONLY_TABLES (database $ro_database)"
}

readonly_user_setup
