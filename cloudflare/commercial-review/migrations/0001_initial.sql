CREATE TABLE IF NOT EXISTS oauth_states (
  state_hash TEXT PRIMARY KEY,
  verifier TEXT NOT NULL,
  expires_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS oauth_states_expiry ON oauth_states(expires_at);
CREATE TABLE IF NOT EXISTS review_sessions (
  token_hash TEXT PRIMARY KEY,
  reviewer_issuer TEXT NOT NULL,
  reviewer_subject TEXT NOT NULL,
  expires_at INTEGER NOT NULL,
  created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS review_sessions_expiry ON review_sessions(expires_at);
CREATE TABLE IF NOT EXISTS ingest_requests (
  request_id TEXT PRIMARY KEY,
  packet_fingerprint TEXT NOT NULL UNIQUE,
  created_at INTEGER NOT NULL
);
CREATE TRIGGER IF NOT EXISTS ingest_requests_no_update BEFORE UPDATE ON ingest_requests BEGIN
  SELECT RAISE(ABORT, 'ingest_requests_append_only');
END;
CREATE TRIGGER IF NOT EXISTS ingest_requests_no_delete BEFORE DELETE ON ingest_requests BEGIN
  SELECT RAISE(ABORT, 'ingest_requests_append_only');
END;
CREATE TABLE IF NOT EXISTS review_packets (
  packet_fingerprint TEXT PRIMARY KEY,
  packet_json TEXT NOT NULL CHECK(json_valid(packet_json)),
  created_at INTEGER NOT NULL
);
CREATE TRIGGER IF NOT EXISTS review_packets_no_update BEFORE UPDATE ON review_packets BEGIN
  SELECT RAISE(ABORT, 'review_packets_append_only');
END;
CREATE TRIGGER IF NOT EXISTS review_packets_no_delete BEFORE DELETE ON review_packets BEGIN
  SELECT RAISE(ABORT, 'review_packets_append_only');
END;
CREATE TABLE IF NOT EXISTS ledger_head (
  id INTEGER PRIMARY KEY CHECK(id = 1),
  head_hash TEXT NOT NULL
);
INSERT OR IGNORE INTO ledger_head(id, head_hash) VALUES (1, '0000000000000000000000000000000000000000000000000000000000000000');
CREATE TABLE IF NOT EXISTS review_events (
  event_id INTEGER PRIMARY KEY AUTOINCREMENT,
  packet_fingerprint TEXT NOT NULL UNIQUE REFERENCES review_packets(packet_fingerprint),
  event_nonce TEXT NOT NULL UNIQUE,
  decision TEXT NOT NULL CHECK(decision IN ('APPROVE_POTENTIAL_FIT', 'REJECT_POTENTIAL_FIT')),
  reviewer_issuer TEXT NOT NULL,
  reviewer_subject TEXT NOT NULL,
  reviewer_session_hash TEXT NOT NULL,
  reviewed_at TEXT NOT NULL,
  evidence_refs_json TEXT NOT NULL CHECK(json_valid(evidence_refs_json)),
  previous_hash TEXT NOT NULL,
  event_json TEXT NOT NULL CHECK(json_valid(event_json)),
  event_hash TEXT NOT NULL UNIQUE
);
CREATE TRIGGER IF NOT EXISTS review_events_chain_guard BEFORE INSERT ON review_events
WHEN NEW.previous_hash != (SELECT head_hash FROM ledger_head WHERE id = 1)
BEGIN SELECT RAISE(ABORT, 'review_ledger_head_conflict'); END;
CREATE TRIGGER IF NOT EXISTS review_events_update_head AFTER INSERT ON review_events
BEGIN UPDATE ledger_head SET head_hash = NEW.event_hash WHERE id = 1; END;
CREATE TRIGGER IF NOT EXISTS ledger_head_guard BEFORE UPDATE ON ledger_head
WHEN NEW.head_hash != (SELECT event_hash FROM review_events ORDER BY event_id DESC LIMIT 1)
BEGIN SELECT RAISE(ABORT, 'review_ledger_head_invalid'); END;
CREATE TRIGGER IF NOT EXISTS review_events_no_update BEFORE UPDATE ON review_events BEGIN
  SELECT RAISE(ABORT, 'review_events_append_only');
END;
CREATE TRIGGER IF NOT EXISTS review_events_no_delete BEFORE DELETE ON review_events BEGIN
  SELECT RAISE(ABORT, 'review_events_append_only');
END;
