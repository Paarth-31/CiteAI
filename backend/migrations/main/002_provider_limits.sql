CREATE TABLE IF NOT EXISTS provider_usage (
    scope varchar(180) NOT NULL,
    period timestamptz NOT NULL,
    requests integer NOT NULL DEFAULT 1,
    PRIMARY KEY (scope, period)
);
