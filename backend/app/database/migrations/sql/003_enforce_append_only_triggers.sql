-- Migration 003: Enforce strict append-only protection on attempts table via database-level triggers

CREATE TRIGGER IF NOT EXISTS trg_prevent_attempts_update
BEFORE UPDATE ON attempts
BEGIN
    SELECT RAISE(ABORT, 'Attempts table is strictly append-only: UPDATE operations are forbidden.');
END;

CREATE TRIGGER IF NOT EXISTS trg_prevent_attempts_delete
BEFORE DELETE ON attempts
BEGIN
    SELECT RAISE(ABORT, 'Attempts table is strictly append-only: DELETE operations are forbidden.');
END;

