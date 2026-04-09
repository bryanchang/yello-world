-- Yello SQLite schema. Single writer, WAL mode. All timestamps are
-- unix-epoch milliseconds (INTEGER) so ordering is cheap and timezone-free.

PRAGMA journal_mode=WAL;
PRAGMA synchronous=NORMAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS markets (
    venue        TEXT NOT NULL,
    market_id    TEXT NOT NULL,
    kind         TEXT NOT NULL,
    base         TEXT NOT NULL,
    quote        TEXT NOT NULL,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    PRIMARY KEY (venue, market_id)
);

CREATE TABLE IF NOT EXISTS market_pairs (
    pair_id    TEXT PRIMARY KEY,
    kind       TEXT NOT NULL,
    legs_json  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS opportunities (
    id            TEXT PRIMARY KEY,
    pair_id       TEXT NOT NULL,
    ts            INTEGER NOT NULL,
    net_edge      REAL NOT NULL,
    size          REAL NOT NULL,
    expected_pnl  REAL NOT NULL,
    payload_json  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_opps_ts ON opportunities(ts);
CREATE INDEX IF NOT EXISTS idx_opps_pair ON opportunities(pair_id, ts);

CREATE TABLE IF NOT EXISTS fills (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    opportunity_id  TEXT NOT NULL,
    venue           TEXT NOT NULL,
    market_id       TEXT NOT NULL,
    side            TEXT NOT NULL,
    price           REAL NOT NULL,
    size            REAL NOT NULL,
    fee             REAL NOT NULL,
    ts              INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_fills_opp ON fills(opportunity_id);
CREATE INDEX IF NOT EXISTS idx_fills_ts ON fills(ts);

CREATE TABLE IF NOT EXISTS balances (
    venue   TEXT NOT NULL,
    asset   TEXT NOT NULL,
    amount  REAL NOT NULL,
    PRIMARY KEY (venue, asset)
);

CREATE TABLE IF NOT EXISTS positions (
    venue       TEXT NOT NULL,
    market_id   TEXT NOT NULL,
    side        TEXT NOT NULL,
    size        REAL NOT NULL,
    avg_price   REAL NOT NULL,
    opened_ts   INTEGER NOT NULL,
    PRIMARY KEY (venue, market_id, side)
);

CREATE TABLE IF NOT EXISTS pnl_snapshots (
    ts          INTEGER PRIMARY KEY,
    realized    REAL NOT NULL,
    unrealized  REAL NOT NULL,
    equity      REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS risk_state (
    key        TEXT PRIMARY KEY,
    value_json TEXT NOT NULL,
    updated_ts INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS skipped_opportunities (
    ts       INTEGER NOT NULL,
    pair_id  TEXT NOT NULL,
    reason   TEXT NOT NULL,
    detail   TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_skipped_ts ON skipped_opportunities(ts);
CREATE INDEX IF NOT EXISTS idx_skipped_reason ON skipped_opportunities(reason, ts);
