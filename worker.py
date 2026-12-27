"""Run as a separate process. A session advisory lock elects one worker per database."""

import logging
import os
import time
from datetime import UTC, datetime

import psycopg
from psycopg import sql

import intelligence
import meetings
from server import CATS
from storage import Postgres, notify, write_lock


def maintain(conn, enabled, cutoff):
    with conn.transaction():
        write_lock(conn)
        expired = conn.execute("SELECT expired FROM runtime").fetchone()[0]
        if not expired and cutoff and datetime.now(UTC) >= cutoff:
            conn.execute(
                "TRUNCATE votes,enrichment,pairs,questions,jobs,staff_sessions,audit,buckets,requests"
            )
            conn.execute("UPDATE settings SET title='Event closed',paused=1")
            conn.execute("UPDATE report SET findings='[]',version=version+1,updated=0")
            conn.execute("UPDATE runtime SET expired=true")
            notify(conn)
            expired = True
        conn.execute("DELETE FROM staff_sessions WHERE expires<=now()")
        conn.execute(
            "DELETE FROM buckets WHERE minute<%s", (int(time.time() // 60) - 1,)
        )
        conn.execute("UPDATE runtime SET heartbeat=now(),ai_enabled=%s", (enabled,))
        return expired


def reserve(conn, limit):
    if not conn.execute(
        """UPDATE runtime SET calls=calls+1 WHERE calls<%s AND NOT expired""", (limit,)
    ).rowcount:
        raise RuntimeError("Event call limit reached")


def run():
    cutoff = os.getenv("PURGE_AT")
    if cutoff:
        cutoff = datetime.fromisoformat(cutoff)
        if not cutoff.tzinfo:
            raise ValueError("PURGE_AT needs a time zone")
    enabled = os.getenv("RELAY_AI") == "1"
    limit = int(os.getenv("AI_CALL_LIMIT", "1000"))
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as conn:
        conn.execute("SELECT pg_advisory_lock(820152)")
        provider = None
        if enabled:
            from provider import Provider

            provider = Provider(reserve=lambda: reserve(conn, limit))
        db = Postgres(conn)
        next_tick = 0
        while True:
            schemas=[r[0] for r in conn.execute("SELECT schema_name FROM public.event_directory ORDER BY slug")]
            maintenance=time.monotonic()>=next_tick
            worked=False
            for schema in schemas:
                conn.execute(sql.SQL("SET search_path TO {}, public").format(sql.Identifier(schema)))
                if maintenance:
                    maintain(conn,enabled,cutoff if schema=="public" else None)
                expired=conn.execute("SELECT expired FROM runtime").fetchone()[0]
                if not expired and provider and intelligence.step(db,provider,CATS):
                    notify(conn)
                    worked=True
            if maintenance:
                try:
                    meetings.poll_teams(conn)
                except Exception as exc:
                    logging.warning("Teams polling failed (%s)",type(exc).__name__)
                next_tick=time.monotonic()+30
            if not worked:
                time.sleep(1)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    run()
