CREATE TABLE IF NOT EXISTS public.lf_demo_video (
    edition text NOT NULL,
    niche text NOT NULL,
    position smallint NOT NULL CHECK(position BETWEEN 1 AND 3),
    source_name text NOT NULL,
    digest text NOT NULL CHECK(length(digest) = 64),
    content bytea NOT NULL CHECK(octet_length(content) BETWEEN 1024 AND 8000000),
    PRIMARY KEY(edition, niche, position),
    UNIQUE(edition, niche, digest)
);
