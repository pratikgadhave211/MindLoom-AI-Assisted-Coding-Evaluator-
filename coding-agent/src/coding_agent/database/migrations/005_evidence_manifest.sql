-- Checkpoint IDs and snapshot references only; conversation stays in the checkpointer.
ALTER TABLE submissions ADD COLUMN IF NOT EXISTS evidence_manifest jsonb;
-- Old attempts have no initial snapshot; leave them explicitly unknown.
ALTER TABLE agent_workspaces ADD COLUMN IF NOT EXISTS initial_snapshot text;
