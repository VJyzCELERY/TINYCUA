-- Rename beta role names to the canonical TinyCUA names; agent ids stay as they are.
UPDATE agent_runs SET role = 'information_digester' WHERE role = 'digester';
UPDATE agent_runs SET role = 'task_analyzer' WHERE role = 'drafter';
UPDATE agent_runs SET role = 'task_assessor' WHERE role = 'assessor';
UPDATE agent_runs SET role = 'task_executor' WHERE role = 'executor';
UPDATE agent_runs SET role = 'result_reviewer' WHERE role = 'reviewer';
