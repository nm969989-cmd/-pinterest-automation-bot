-- D1 (SQLite) schema for privacy-friendly Cloudflare edge event logging.
-- Zero cookies, zero raw IP addresses, zero User-Agent strings stored.
-- Apply with: npx wrangler d1 execute animanoizing-events --remote --file=migrations/0001_events.sql

CREATE TABLE IF NOT EXISTS edge_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT NOT NULL,
  event_type TEXT NOT NULL,
  path TEXT NOT NULL DEFAULT '',
  query TEXT NOT NULL DEFAULT '',
  code TEXT NOT NULL DEFAULT '',
  merchant TEXT NOT NULL DEFAULT '',
  src TEXT NOT NULL DEFAULT '',
  country TEXT NOT NULL DEFAULT '',
  visitor_key TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_edge_events_ts ON edge_events (ts);
CREATE INDEX IF NOT EXISTS idx_edge_events_type_code ON edge_events (event_type, code);
