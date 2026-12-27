CREATE EXTENSION IF NOT EXISTS vector;
CREATE TABLE settings(id int PRIMARY KEY CHECK(id=1), title text NOT NULL, paused int NOT NULL);
INSERT INTO settings VALUES(1,'Conference Q&A',0);
CREATE TABLE questions(
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  body text NOT NULL, name text NOT NULL, mode text NOT NULL,
  cat text NOT NULL, created bigint NOT NULL, answer text NOT NULL DEFAULT '',
  done int NOT NULL DEFAULT 0, hidden int NOT NULL DEFAULT 0
);
CREATE TABLE votes(q bigint REFERENCES questions ON DELETE CASCADE, visitor text, PRIMARY KEY(q,visitor));
CREATE TABLE enrichment(
  q bigint PRIMARY KEY REFERENCES questions ON DELETE CASCADE,
  source text DEFAULT 'Local', cluster bigint, vector vector(512),
  consent int NOT NULL DEFAULT 0, revision bigint NOT NULL DEFAULT 0
);
CREATE TABLE pairs(
  a bigint REFERENCES questions ON DELETE CASCADE, b bigint REFERENCES questions ON DELETE CASCADE,
  reason text, state text DEFAULT 'pending', PRIMARY KEY(a,b), CHECK(a<b)
);
CREATE TABLE jobs(q bigint, kind text, due double precision, tries int DEFAULT 0, PRIMARY KEY(q,kind));
CREATE INDEX ready_jobs ON jobs(due) WHERE tries<3;
CREATE TABLE report(id int PRIMARY KEY, version bigint DEFAULT 0, findings text DEFAULT '[]', updated bigint DEFAULT 0);
INSERT INTO report(id) VALUES(1);
CREATE TABLE runtime(
  id int PRIMARY KEY CHECK(id=1), serial_no bigint DEFAULT 0, calls bigint DEFAULT 0,
  heartbeat timestamptz, expired boolean DEFAULT false, ai_enabled boolean DEFAULT false
);
INSERT INTO runtime(id) VALUES(1);
CREATE TABLE staff_sessions(
  digest text PRIMARY KEY, issuer text NOT NULL, subject text NOT NULL, expires timestamptz NOT NULL
);
CREATE TABLE audit(
  created timestamptz DEFAULT now(), subject text NOT NULL, operation text NOT NULL,
  question bigint, action text
);
CREATE TABLE buckets(client text, minute bigint, hits int DEFAULT 1, PRIMARY KEY(client,minute));
CREATE TABLE requests(visitor text, request_id text, PRIMARY KEY(visitor,request_id));
