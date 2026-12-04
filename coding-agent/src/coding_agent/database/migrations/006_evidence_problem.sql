-- Keep the problem the user received even if the challenge is edited later.
ALTER TABLE agent_workspaces ADD COLUMN IF NOT EXISTS challenge_problem text;
