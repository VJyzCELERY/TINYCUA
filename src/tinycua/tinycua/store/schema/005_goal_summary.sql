-- A short goal summary for task-focused agents; '' on goals written before it.
ALTER TABLE worker_goals ADD COLUMN summary TEXT NOT NULL DEFAULT '';
