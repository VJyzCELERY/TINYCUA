-- Link agents of an execute_task delegation chain to their task (NULL otherwise).
ALTER TABLE agent_runs ADD COLUMN task_id INTEGER;
