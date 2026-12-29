from contextlib import contextmanager

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from . import config

pool = ConnectionPool(config.DATABASE_URL, kwargs={'row_factory': dict_row}, open=False)


@contextmanager
def transaction(*, workflow: bool = False):
    with pool.connection() as conn:
        if workflow:
            conn.execute('SELECT pg_advisory_xact_lock(482904)')
        yield conn


def migrate():
    with transaction(workflow=True) as conn:
        conn.execute('CREATE TABLE IF NOT EXISTS schema_migrations (name text PRIMARY KEY)')
        for migration in sorted((config.ROOT / 'database').glob('*.sql')):
            if not conn.execute('SELECT 1 FROM schema_migrations WHERE name = %s', (migration.name,)).fetchone():
                conn.execute(migration.read_text(encoding='utf-8'), prepare=False)
                conn.execute('INSERT INTO schema_migrations (name) VALUES (%s)', (migration.name,))
