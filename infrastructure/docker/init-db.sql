-- Enable TimescaleDB extension
CREATE EXTENSION IF NOT EXISTS timescaledb CASCADE;

-- ── Historical ticks hypertable ─────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS ticks_historical (
    timestamp_ms     BIGINT       NOT NULL,
    market_id        TEXT         NOT NULL,
    instrument_id    TEXT         NOT NULL,
    instrument_type  TEXT         NOT NULL,
    strike           NUMERIC,
    expiry           DATE,
    spot             NUMERIC,
    ltp              NUMERIC,
    bid              NUMERIC,
    ask              NUMERIC,
    volume           BIGINT,
    oi               BIGINT,
    delta            NUMERIC,
    gamma            NUMERIC,
    theta            NUMERIC,
    vega             NUMERIC,
    iv               NUMERIC,
    ofi              NUMERIC,
    source           TEXT,
    source_confidence NUMERIC,
    PRIMARY KEY (timestamp_ms, market_id, instrument_id)
);
SELECT create_hypertable('ticks_historical', 'timestamp_ms',
    chunk_time_interval => 86400000,
    if_not_exists => TRUE);
SELECT add_compression_policy('ticks_historical', INTERVAL '7 days', if_not_exists => TRUE);

-- ── UMSV audit log ─────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS umsv_audit (
    id               BIGSERIAL,
    timestamp_ms     BIGINT       NOT NULL,
    market_id        TEXT         NOT NULL,
    signal_state     TEXT         NOT NULL,
    signal_confidence NUMERIC     NOT NULL,
    market_bias      NUMERIC      NOT NULL,
    instability_score NUMERIC     NOT NULL,
    volatility_score  NUMERIC     NOT NULL,
    comfort_range_low NUMERIC,
    comfort_range_high NUMERIC,
    sav_json         JSONB,
    data_flags       JSONB,
    param_version    TEXT         NOT NULL DEFAULT 'v3.0.0',
    PRIMARY KEY (timestamp_ms, market_id)
);
SELECT create_hypertable('umsv_audit', 'timestamp_ms',
    chunk_time_interval => 86400000,
    if_not_exists => TRUE);

-- ── Read outcomes (Yesterday's Read) ────────────────────────────────────────
CREATE TABLE IF NOT EXISTS read_outcomes (
    id               BIGSERIAL PRIMARY KEY,
    trade_date       DATE         NOT NULL,
    market_id        TEXT         NOT NULL,
    dominant_state   TEXT         NOT NULL,
    outcome          TEXT         NOT NULL,  -- held | missed | chop_avoided
    market_move_pct  NUMERIC,
    created_at       TIMESTAMPTZ  DEFAULT NOW(),
    UNIQUE (trade_date, market_id)
);

-- ── Trade plans (user journal) ───────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS trade_plans (
    id               UUID         PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id          UUID         NOT NULL,
    created_at       TIMESTAMPTZ  DEFAULT NOW(),
    market_id        TEXT         NOT NULL,
    direction        TEXT         NOT NULL,
    style            TEXT         NOT NULL,
    risk_appetite    TEXT         NOT NULL,
    capital_at_risk  NUMERIC      NOT NULL,
    exit_plan        TEXT         NOT NULL,
    validation_json  JSONB,
    umsv_snapshot    JSONB,
    outcome          TEXT,
    outcome_notes    TEXT,
    outcome_at       TIMESTAMPTZ
);

-- ── Users ───────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS users (
    id               UUID         PRIMARY KEY DEFAULT gen_random_uuid(),
    email            TEXT         UNIQUE NOT NULL,
    first_name       TEXT,
    hashed_password  TEXT,
    is_active        BOOLEAN      DEFAULT TRUE,
    created_at       TIMESTAMPTZ  DEFAULT NOW(),
    notification_brief BOOLEAN    DEFAULT TRUE,
    notification_state_change BOOLEAN DEFAULT TRUE
);

-- ── Calendar events ─────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS market_calendar (
    id               BIGSERIAL    PRIMARY KEY,
    event_date       DATE         NOT NULL,
    event_time       TIME,
    event_name       TEXT         NOT NULL,
    expected_impact  TEXT,
    source           TEXT         DEFAULT 'manual'
);

CREATE INDEX IF NOT EXISTS idx_calendar_date ON market_calendar (event_date);
CREATE INDEX IF NOT EXISTS idx_read_outcomes_date ON read_outcomes (trade_date, market_id);
CREATE INDEX IF NOT EXISTS idx_trade_plans_user ON trade_plans (user_id, created_at DESC);
