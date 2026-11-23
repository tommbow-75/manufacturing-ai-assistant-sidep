-- Schema for the AI4I 2020 predictive-maintenance data.
-- Runs automatically on the first start of the MySQL container
-- (mounted into /docker-entrypoint-initdb.d), inside MYSQL_DATABASE.
-- Design notes: docs/schema.md


-- Machine master data. SIMULATED: AI4I has no machine identifier.
CREATE TABLE machines (
    machine_id    TINYINT UNSIGNED NOT NULL,
    machine_name  VARCHAR(50)      NOT NULL,
    is_simulated  BOOLEAN          NOT NULL DEFAULT TRUE,
    PRIMARY KEY (machine_id)
) COMMENT = 'Simulated machine master (AI4I has no machine id)';

INSERT INTO machines (machine_id, machine_name) VALUES
    (1, 'Machine 01'), (2, 'Machine 02'), (3, 'Machine 03'), (4, 'Machine 04'),
    (5, 'Machine 05'), (6, 'Machine 06'), (7, 'Machine 07'), (8, 'Machine 08'),
    (9, 'Machine 09'), (10, 'Machine 10');

-- One row per ETL execution: the audit trail for every load.
CREATE TABLE etl_runs (
    run_id          BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    source_file     VARCHAR(255)    NOT NULL,
    file_sha256     CHAR(64)        NOT NULL,
    status          ENUM('running', 'success', 'failed', 'skipped') NOT NULL,
    started_at      DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
    finished_at     DATETIME        NULL,
    rows_read       INT UNSIGNED    NOT NULL DEFAULT 0,
    rows_inserted   INT UNSIGNED    NOT NULL DEFAULT 0,
    rows_updated    INT UNSIGNED    NOT NULL DEFAULT 0,
    rows_unchanged  INT UNSIGNED    NOT NULL DEFAULT 0,
    rows_rejected   INT UNSIGNED    NOT NULL DEFAULT 0,
    error_message   TEXT            NULL,
    quality_report  JSON            NULL COMMENT 'Warnings and failure rates (etl/quality.py); success runs only',
    PRIMARY KEY (run_id),
    KEY idx_etl_runs_file (file_sha256, status)
);

-- Cleaned sensor readings: one row per AI4I record (natural key = UDI).
CREATE TABLE sensor_readings (
    udi                   INT UNSIGNED      NOT NULL,
    product_id            VARCHAR(10)       NOT NULL,
    quality_type          ENUM('L', 'M', 'H') NOT NULL,
    machine_id            TINYINT UNSIGNED  NOT NULL COMMENT 'SIMULATED',
    reading_ts            DATETIME          NOT NULL COMMENT 'SIMULATED',
    air_temp_k            DECIMAL(5,1)      NOT NULL,
    process_temp_k        DECIMAL(5,1)      NOT NULL,
    rotational_speed_rpm  SMALLINT UNSIGNED NOT NULL,
    torque_nm             DECIMAL(5,1)      NOT NULL,
    tool_wear_min         SMALLINT UNSIGNED NOT NULL,
    machine_failure       BOOLEAN           NOT NULL,
    twf                   BOOLEAN           NOT NULL,
    hdf                   BOOLEAN           NOT NULL,
    pwf                   BOOLEAN           NOT NULL,
    osf                   BOOLEAN           NOT NULL,
    rnf                   BOOLEAN           NOT NULL,
    row_hash              CHAR(64)          NOT NULL COMMENT 'SHA-256 of the cleaned values',
    etl_run_id            BIGINT UNSIGNED   NOT NULL COMMENT 'Run that last inserted or changed this row',
    created_at            DATETIME          NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at            DATETIME          NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (udi),
    KEY idx_readings_machine_ts (machine_id, reading_ts),
    KEY idx_readings_ts (reading_ts),
    CONSTRAINT fk_readings_machine FOREIGN KEY (machine_id) REFERENCES machines (machine_id),
    CONSTRAINT fk_readings_run     FOREIGN KEY (etl_run_id) REFERENCES etl_runs (run_id)
);

-- Rows that failed validation. Kept with the reason instead of stopping the batch.
CREATE TABLE etl_rejects (
    reject_id   BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    run_id      BIGINT UNSIGNED NOT NULL,
    line_no     INT UNSIGNED    NOT NULL COMMENT 'Line number in the source CSV (header = 1)',
    raw_line    TEXT            NOT NULL,
    reason      VARCHAR(255)    NOT NULL,
    created_at  DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (reject_id),
    KEY idx_rejects_run (run_id),
    CONSTRAINT fk_rejects_run FOREIGN KEY (run_id) REFERENCES etl_runs (run_id)
);
