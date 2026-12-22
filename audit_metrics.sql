-- Run once as the application owner. No data from Telegram is required.
CREATE TABLE IF NOT EXISTS public.lf_audit_daily (
    day date PRIMARY KEY,
    metrics jsonb NOT NULL CHECK (jsonb_typeof(metrics) = 'object'),
    captured_at timestamptz NOT NULL
);
