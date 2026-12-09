-- ServiceMate schema (SQLite). All data is synthetic.
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS areas (
  area_id   INTEGER PRIMARY KEY,
  name      TEXT NOT NULL UNIQUE COLLATE NOCASE
);
CREATE TABLE IF NOT EXISTS customers (
  customer_id TEXT PRIMARY KEY CHECK (customer_id GLOB 'C[0-9][0-9][0-9][0-9]'),
  name        TEXT NOT NULL,
  phone       TEXT NOT NULL,
  email       TEXT NOT NULL,
  address     TEXT NOT NULL,
  area_id     INTEGER NOT NULL REFERENCES areas(area_id),
  meter_no    TEXT NOT NULL UNIQUE,
  tariff      TEXT NOT NULL,
  status      TEXT NOT NULL CHECK (status IN ('ACTIVE','DISCONNECTED')),
  pin_salt    TEXT NOT NULL,
  pin_hash    TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS bills (
  bill_id      TEXT PRIMARY KEY,
  customer_id  TEXT NOT NULL REFERENCES customers(customer_id),
  period_start TEXT NOT NULL,
  period_end   TEXT NOT NULL,
  units        INTEGER NOT NULL CHECK (units >= 0),
  amount       REAL NOT NULL CHECK (amount >= 0),
  due_date     TEXT NOT NULL,
  status       TEXT NOT NULL CHECK (status IN ('PAID','UNPAID')),
  UNIQUE (customer_id, period_start)
);
CREATE INDEX IF NOT EXISTS ix_bills_customer ON bills(customer_id, period_start DESC);

CREATE TABLE IF NOT EXISTS outages (
  outage_id    TEXT PRIMARY KEY,
  area_id      INTEGER NOT NULL REFERENCES areas(area_id),
  kind         TEXT NOT NULL CHECK (kind IN ('UNPLANNED','PLANNED')),
  status       TEXT NOT NULL CHECK (status IN ('ACTIVE','SCHEDULED','RESOLVED')),
  cause        TEXT NOT NULL,
  started_at   TEXT NOT NULL,
  est_restore  TEXT            -- NULL means no estimate has been recorded
);
CREATE INDEX IF NOT EXISTS ix_outages_area ON outages(area_id, status);

CREATE TABLE IF NOT EXISTS meter_readings (
  reading_id   INTEGER PRIMARY KEY AUTOINCREMENT,
  customer_id  TEXT NOT NULL REFERENCES customers(customer_id),
  meter_no     TEXT NOT NULL,
  reading      INTEGER NOT NULL CHECK (reading >= 0),
  reading_date TEXT NOT NULL,
  source       TEXT NOT NULL CHECK (source IN ('FIELD','CUSTOMER'))
);
CREATE INDEX IF NOT EXISTS ix_readings_customer ON meter_readings(customer_id, reading_date DESC);

-- One row per accepted customer submission. Two UNIQUE constraints make duplicates impossible.
CREATE TABLE IF NOT EXISTS meter_submissions (
  reference       TEXT PRIMARY KEY,
  customer_id     TEXT NOT NULL REFERENCES customers(customer_id),
  meter_no        TEXT NOT NULL,
  cycle           TEXT NOT NULL,              -- YYYY-MM
  previous        INTEGER NOT NULL,
  reading         INTEGER NOT NULL,
  submitted_at    TEXT NOT NULL,
  idempotency_key TEXT NOT NULL UNIQUE,
  reading_id      INTEGER NOT NULL REFERENCES meter_readings(reading_id),
  UNIQUE (customer_id, cycle),
  CHECK (reading >= previous)
);

-- Long-term memory: semantic facts and preferences (one live value per key).
CREATE TABLE IF NOT EXISTS memory_facts (
  fact_id     INTEGER PRIMARY KEY AUTOINCREMENT,
  customer_id TEXT NOT NULL REFERENCES customers(customer_id),
  key         TEXT NOT NULL,
  value       TEXT NOT NULL,
  importance  REAL NOT NULL DEFAULT 0.5,
  version     INTEGER NOT NULL DEFAULT 1,
  created_at  TEXT NOT NULL,
  updated_at  TEXT NOT NULL,
  UNIQUE (customer_id, key)
);
-- Long-term memory: episodic events (past requests, transactions).
CREATE TABLE IF NOT EXISTS memory_events (
  event_id    INTEGER PRIMARY KEY AUTOINCREMENT,
  customer_id TEXT NOT NULL REFERENCES customers(customer_id),
  event_date  TEXT NOT NULL,
  kind        TEXT NOT NULL,
  summary     TEXT NOT NULL,
  importance  REAL NOT NULL DEFAULT 0.5
);
CREATE INDEX IF NOT EXISTS ix_events_customer ON memory_events(customer_id, event_date DESC);
-- Inverted index used for retrieval. Forget must clear this too.
CREATE TABLE IF NOT EXISTS memory_index (
  customer_id TEXT NOT NULL,
  item_type   TEXT NOT NULL CHECK (item_type IN ('fact','event')),
  item_id     INTEGER NOT NULL,
  term        TEXT NOT NULL,
  PRIMARY KEY (customer_id, item_type, item_id, term)
);

CREATE TABLE IF NOT EXISTS sessions (
  session_id  TEXT PRIMARY KEY,
  customer_id TEXT NOT NULL REFERENCES customers(customer_id),
  started_at  TEXT NOT NULL,
  updated_at  TEXT NOT NULL,
  closed      INTEGER NOT NULL DEFAULT 0,
  state_json  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_sessions_customer ON sessions(customer_id, updated_at DESC);
CREATE TABLE IF NOT EXISTS turns (
  turn_id    INTEGER PRIMARY KEY AUTOINCREMENT,
  session_id TEXT NOT NULL REFERENCES sessions(session_id) ON DELETE CASCADE,
  turn_no    INTEGER NOT NULL,
  role       TEXT NOT NULL CHECK (role IN ('user','assistant')),
  text       TEXT NOT NULL,
  digest     TEXT
);
CREATE INDEX IF NOT EXISTS ix_turns_session ON turns(session_id, turn_id);
-- Every data change is proposed here first; only an explicit customer "yes" moves it to DONE.
CREATE TABLE IF NOT EXISTS pending_actions (
  action_id   TEXT PRIMARY KEY,
  session_id  TEXT NOT NULL REFERENCES sessions(session_id) ON DELETE CASCADE,
  customer_id TEXT NOT NULL REFERENCES customers(customer_id),
  tool        TEXT NOT NULL,
  args_json   TEXT NOT NULL,
  preview     TEXT NOT NULL,
  status      TEXT NOT NULL CHECK (status IN ('AWAITING','DONE','CANCELLED','FAILED')),
  created_at  TEXT NOT NULL,
  result_json TEXT
);
CREATE INDEX IF NOT EXISTS ix_pending ON pending_actions(session_id, status);
