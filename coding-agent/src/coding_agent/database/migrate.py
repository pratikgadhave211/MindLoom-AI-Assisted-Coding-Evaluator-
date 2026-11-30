from pathlib import Path

from .connection import connect


def apply_migrations(connection):
    """Apply each SQL migration once, including when several workers start together."""
    folder = Path(__file__).parent / 'migrations'
    with connection.transaction():
        # Keep the version check and schema changes together across processes.
        connection.execute("SELECT pg_advisory_xact_lock(hashtext('mindloom_schema_migrations'))")
        connection.execute('CREATE TABLE IF NOT EXISTS schema_migrations (version text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())')
        for path in sorted(folder.glob('*.sql')):
            exists = connection.execute('SELECT 1 FROM schema_migrations WHERE version = %s', (path.name,)).fetchone()
            if not exists:
                connection.execute(path.read_text(encoding='utf-8'), prepare=False)
                connection.execute('INSERT INTO schema_migrations (version) VALUES (%s)', (path.name,))


def main():
    from ..config import load_config

    database_url = load_config().checkpoint_database_url
    if not database_url:
        raise SystemExit('Set CHECKPOINT_DATABASE_URL in coding-agent/.env first.')
    with connect(database_url) as connection:
        apply_migrations(connection)
    print('Database migrations applied.')


if __name__ == '__main__':
    main()
