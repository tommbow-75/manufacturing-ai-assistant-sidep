-- Prediction log (D21, ticket 08): one row per reading answered by POST /predict.
-- Runs automatically after 01_schema.sql when the MySQL data volume is empty.
-- On a database that already has data, apply it once without losing anything
-- (IF NOT EXISTS: running it again changes nothing):
--   docker compose exec -T mysql sh -c 'mysql -u"$MYSQL_USER" -p"$MYSQL_PASSWORD" "$MYSQL_DATABASE"' < db/init/02_prediction_logs.sql
-- Design notes: docs/schema.md

CREATE TABLE IF NOT EXISTS prediction_logs (
    log_id                BIGINT UNSIGNED   NOT NULL AUTO_INCREMENT,
    request_id            CHAR(36)          NOT NULL COMMENT 'UUID of the POST /predict call; shared by the rows of one batch',
    item_index            SMALLINT UNSIGNED NOT NULL COMMENT 'Position of the reading in that request, from 0',
    predicted_at          DATETIME(3)       NOT NULL DEFAULT CURRENT_TIMESTAMP(3) COMMENT 'Written right after the response (MySQL server time)',
    model_version         VARCHAR(64)       NOT NULL,
    -- The raw reading exactly as the model received it (D20); no derived features.
    quality_type          ENUM('L', 'M', 'H') NOT NULL,
    air_temp_k            DOUBLE            NOT NULL,
    process_temp_k        DOUBLE            NOT NULL,
    rotational_speed_rpm  SMALLINT UNSIGNED NOT NULL,
    torque_nm             DOUBLE            NOT NULL,
    tool_wear_min         SMALLINT UNSIGNED NOT NULL,
    -- The answer.
    failure_probability   DOUBLE            NOT NULL,
    threshold             DOUBLE            NOT NULL COMMENT 'Cost-based threshold of that model version',
    failure_predicted     BOOLEAN           NOT NULL COMMENT 'failure_probability >= threshold',
    PRIMARY KEY (log_id),
    UNIQUE KEY uq_prediction_logs_request (request_id, item_index),
    KEY idx_prediction_logs_version (model_version, log_id),
    KEY idx_prediction_logs_time (predicted_at)
) COMMENT = 'One row per reading answered by POST /predict (ticket 08)';
