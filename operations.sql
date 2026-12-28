-- Additive only. Applied by the offline backup/verification command, never by web startup.
CREATE TABLE IF NOT EXISTS lf_runs(snapshot uuid NOT NULL,day date NOT NULL,at timestamptz DEFAULT now());
CREATE INDEX IF NOT EXISTS lf_runs_day ON lf_runs(snapshot,day);
CREATE TABLE IF NOT EXISTS lf_usage(day date,worker uuid,counts jsonb NOT NULL,PRIMARY KEY(day,worker));
CREATE TABLE IF NOT EXISTS lf_metric(
  eid bytea PRIMARY KEY, day date NOT NULL, niche text NOT NULL, variant text NOT NULL,
  kind text NOT NULL, account text NOT NULL, recorded timestamptz DEFAULT clock_timestamp());
CREATE INDEX IF NOT EXISTS lf_metric_account ON lf_metric(account,kind,recorded DESC);
CREATE TABLE IF NOT EXISTS lf_day(
  day date,niche text,variant text,kind text,n integer NOT NULL,
  PRIMARY KEY(day,niche,variant,kind));
CREATE TABLE IF NOT EXISTS lf_contact(
  customer bytea PRIMARY KEY, label bytea NOT NULL, niche text NOT NULL,
  variant text NOT NULL, account text NOT NULL, sent date, last_at timestamptz,
  stage text DEFAULT 'cold', follow date, note bytea);
CREATE TABLE IF NOT EXISTS lf_cash(
  id uuid PRIMARY KEY, day date NOT NULL, kind text CHECK(kind IN ('income','expense')),
  customer bytea REFERENCES lf_contact(customer), label bytea NOT NULL,
  niche text NOT NULL, service bytea NOT NULL, amount numeric(16,2) NOT NULL CHECK(amount>0),
  currency text NOT NULL, source text NOT NULL);
CREATE INDEX IF NOT EXISTS lf_cash_day ON lf_cash(day);
CREATE INDEX IF NOT EXISTS lf_cash_customer ON lf_cash(customer);
CREATE TABLE IF NOT EXISTS lf_notice(day date, name text, PRIMARY KEY(day,name));
CREATE TABLE IF NOT EXISTS lf_limits(id bytea PRIMARY KEY,day date,account text,reason text,previous text[]);

-- Daily website videos. Telegram retains the actual videos. Store only file IDs.
CREATE TABLE IF NOT EXISTS lf_case(
 id uuid PRIMARY KEY, created date NOT NULL, host text UNIQUE NOT NULL, niche text NOT NULL,
 draft jsonb NOT NULL, video text, review_id bigint,
 status text NOT NULL DEFAULT 'uploading' CHECK(status IN
 ('uploading','pending','queued','skipped','sending','published','uncertain')),
 slot date UNIQUE, number integer UNIQUE, posted_id bigint);
CREATE INDEX IF NOT EXISTS lf_case_day ON lf_case(created);
CREATE TABLE IF NOT EXISTS lf_case_calls(day date PRIMARY KEY, n int NOT NULL);

-- Owner-only audit, durable media references and bounded cold storage.
CREATE TABLE IF NOT EXISTS lf_album_cache (
 tag text PRIMARY KEY, body bytea NOT NULL);
CREATE TABLE IF NOT EXISTS lf_history (
 snapshot uuid NOT NULL, tag text NOT NULL, body bytea NOT NULL,
 PRIMARY KEY(snapshot,tag));
CREATE TABLE IF NOT EXISTS lf_layout (
 snapshot uuid PRIMARY KEY, body bytea NOT NULL);
CREATE TABLE IF NOT EXISTS lf_greeting_budget (
 day date NOT NULL, peer bytea NOT NULL, PRIMARY KEY(day,peer));
CREATE TABLE IF NOT EXISTS lf_inspection (
 id uuid PRIMARY KEY, source bytea NOT NULL, target bytea NOT NULL, kind text NOT NULL,
 created date NOT NULL, status text NOT NULL, payload bytea NOT NULL,
 due timestamptz, touched timestamptz DEFAULT now() NOT NULL,
 UNIQUE(kind,source,target));
CREATE INDEX IF NOT EXISTS lf_inspection_due ON lf_inspection(status,due);
CREATE TABLE IF NOT EXISTS lf_inspection_budget (
 day date,kind text,n integer NOT NULL, PRIMARY KEY(day,kind));
