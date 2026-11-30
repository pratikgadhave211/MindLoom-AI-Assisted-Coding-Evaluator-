import psycopg
from psycopg.rows import dict_row


def connect(database_url):
    """Open an application database connection."""
    return psycopg.connect(database_url, autocommit=True, row_factory=dict_row)
