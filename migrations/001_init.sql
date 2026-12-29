-- Tenant isolation in the database as well as in the gateway.
-- The service connects as fundgate_app and runs, per transaction:
--   SELECT set_config('app.fund', '<fund from the verified token>', true);
-- With no fund set, every query returns nothing.

CREATE ROLE fundgate_app NOLOGIN NOBYPASSRLS;

CREATE TABLE members (
  fund       text NOT NULL,
  member_id  text NOT NULL,
  name       text NOT NULL,
  email      text NOT NULL,
  dob        date NOT NULL,
  ssn_cipher bytea NOT NULL,          -- encrypted by the service with a KMS data key
  PRIMARY KEY (fund, member_id)
);

CREATE TABLE claims (
  fund          text NOT NULL,
  claim_id      text NOT NULL,
  member_id     text NOT NULL,
  status        text NOT NULL,
  provider_note text NOT NULL DEFAULT '',
  PRIMARY KEY (fund, claim_id),
  FOREIGN KEY (fund, member_id) REFERENCES members (fund, member_id)
);

-- One row per agent session that has read outside text. There is no DELETE grant.
CREATE TABLE session_locks (
  fund       text NOT NULL,
  session_id text NOT NULL,
  source     text NOT NULL,
  locked_at  timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (fund, session_id)
);

CREATE TABLE approvals (
  id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  fund        text NOT NULL,
  session_id  text NOT NULL,
  tool        text NOT NULL,
  args_digest text NOT NULL,
  status      text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'used')),
  approver    text,
  CHECK (status = 'pending' OR approver IS NOT NULL)
);

CREATE TABLE audit_log (
  fund      text NOT NULL,
  n         bigint NOT NULL,
  event     jsonb NOT NULL,           -- digests and decisions only, no PHI
  prev_hash text NOT NULL,
  hash      text NOT NULL,
  PRIMARY KEY (fund, n)
);

DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['members', 'claims', 'session_locks', 'approvals', 'audit_log'] LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
    EXECUTE format(
      'CREATE POLICY one_fund ON %I USING (fund = current_setting(''app.fund'', true)) '
      'WITH CHECK (fund = current_setting(''app.fund'', true))', t);
  END LOOP;
END $$;

GRANT SELECT, UPDATE (email) ON members TO fundgate_app;
GRANT SELECT ON claims TO fundgate_app;
GRANT SELECT, INSERT ON session_locks TO fundgate_app;
GRANT SELECT, INSERT, UPDATE (status, approver) ON approvals TO fundgate_app;
GRANT SELECT, INSERT ON audit_log TO fundgate_app;   -- append only
