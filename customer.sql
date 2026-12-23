CREATE TABLE IF NOT EXISTS public.ad_customer (
    customer bytea PRIMARY KEY,
    profile bytea,
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS public.ad_dialog (
    seq bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    customer bytea NOT NULL REFERENCES public.ad_customer(customer),
    event_key text NOT NULL,
    body bytea NOT NULL,
    recorded_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE(customer, event_key)
);
CREATE INDEX IF NOT EXISTS ad_dialog_order ON public.ad_dialog(customer, seq);
CREATE TABLE IF NOT EXISTS public.ad_check (
    id uuid PRIMARY KEY,
    customer bytea NOT NULL REFERENCES public.ad_customer(customer),
    payload bytea NOT NULL,
    status text NOT NULL CHECK (status IN ('new','checking','waiting','ready','done')),
    due timestamptz NOT NULL DEFAULT now(),
    created timestamptz NOT NULL DEFAULT now(),
    cancelled boolean NOT NULL DEFAULT false
);
CREATE UNIQUE INDEX IF NOT EXISTS ad_one_active ON public.ad_check(customer)
    WHERE status <> 'done' AND NOT cancelled;
CREATE INDEX IF NOT EXISTS ad_work ON public.ad_check(due) WHERE status <> 'done';

CREATE TABLE IF NOT EXISTS public.ad_control (
    customer bytea PRIMARY KEY,
    slot bytea NOT NULL,
    confirmed boolean NOT NULL DEFAULT false,
    manual boolean NOT NULL DEFAULT false,
    blocked boolean NOT NULL DEFAULT false,
    closed boolean NOT NULL DEFAULT false,
    greeting_id bigint,
    reminder_id bigint,
    reminder_at timestamptz,
    reminder_pending timestamptz
);
