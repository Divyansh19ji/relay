"""Hosted database boundary. One database per event, shared by API and worker."""

import json
import os
from pathlib import Path

import psycopg

MIGRATIONS = Path(__file__).parent / "migrations"


def migrate(conn):
    with conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(820151)")
        conn.execute("CREATE TABLE IF NOT EXISTS migrations(name text PRIMARY KEY)")
        for path in sorted(MIGRATIONS.glob("*.sql")):
            if not conn.execute(
                "SELECT 1 FROM migrations WHERE name=%s", (path.name,)
            ).fetchone():
                conn.execute(path.read_text(encoding="utf-8"))
                conn.execute("INSERT INTO migrations VALUES(%s)", (path.name,))


def row_factory(cursor):
    """Support positional access and conversion to dict like SQLite rows."""
    fields = {col.name: i for i, col in enumerate(cursor.description or [])}

    class Row(tuple):
        def keys(self):
            return fields.keys()

        def __getitem__(self, key):
            return super().__getitem__(fields[key] if isinstance(key, str) else key)

    return Row


def write_lock(conn):
    # One event. Serialize only short write transactions, never provider requests.
    conn.execute("SELECT id FROM settings WHERE id=1 FOR UPDATE")


def notify(conn):
    conn.execute("UPDATE runtime SET serial_no=serial_no+1 WHERE id=1")


class Postgres:
    """Shared service SQL uses positional question-mark parameters."""

    def __init__(self, conn):
        self.conn = conn

    def execute(self, sql, args=()):
        return self.conn.cursor(row_factory=row_factory).execute(
            sql.replace("?", "%s"), args
        )

    def executemany(self, sql, rows):
        self.conn.cursor().executemany(sql.replace("?", "%s"), rows)

    def __enter__(self):
        self.transaction = self.conn.transaction()
        self.transaction.__enter__()
        return self

    def __exit__(self, *args):
        return self.transaction.__exit__(*args)

    def begin_write(self):
        write_lock(self.conn)

    def nearest(self, q, vector):
        return self.conn.execute(
            """SELECT id,body FROM questions JOIN enrichment ON q=id
               WHERE hidden=0 AND consent=1 AND vector IS NOT NULL AND id<>%s
               ORDER BY vector <=> %s::vector, id LIMIT 5""",
            (q, json.dumps(vector)),
        ).fetchall()


if __name__ == "__main__":
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as conn:
        migrate(conn)
