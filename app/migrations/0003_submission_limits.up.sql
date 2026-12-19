-- One bounded counter per employee, shared by all application workers.
CREATE TABLE submission_limits (
  user_id uuid PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
  minute timestamptz NOT NULL,
  attempts smallint NOT NULL CHECK (attempts BETWEEN 1 AND 12)
);
