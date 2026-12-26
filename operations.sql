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
