from .connection import connect


def list_challenges(database_url):
    """Return public catalog details, keeping template references on the server."""
    with connect(database_url) as connection:
        return connection.execute(
            'SELECT id, title, summary FROM challenges WHERE is_active = true ORDER BY id'
        ).fetchall()
