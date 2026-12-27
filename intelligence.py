"""Durable work for a single Relay server. Run one worker thread per database."""
import json
import logging
import sqlite3
import time
from contextlib import closing


def setup(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS enrichment(
        q INTEGER PRIMARY KEY, source TEXT DEFAULT 'Local', cluster INTEGER, vector TEXT,
        consent INTEGER DEFAULT 0, revision INTEGER DEFAULT 0);
    INSERT OR IGNORE INTO enrichment(q,source) SELECT id,'Existing' FROM questions;
    CREATE TABLE IF NOT EXISTS pairs(
        a INTEGER, b INTEGER, reason TEXT, state TEXT DEFAULT 'pending', PRIMARY KEY(a,b));
    CREATE TABLE IF NOT EXISTS jobs(
        q INTEGER, kind TEXT, due REAL, tries INTEGER DEFAULT 0, PRIMARY KEY(q,kind));
    CREATE TABLE IF NOT EXISTS report(
        id INTEGER PRIMARY KEY, version INTEGER DEFAULT 0, findings TEXT DEFAULT '[]',
        updated INTEGER DEFAULT 0);
    INSERT OR IGNORE INTO report(id) VALUES(1);
    """)


def invalidate(db, immediate=False, preserve=False):
    if not preserve:
        db.execute("UPDATE report SET version=version+1, findings='[]'")
    if not db.execute("""SELECT 1 FROM enrichment JOIN questions ON id=q
                         WHERE consent=1 AND hidden=0 LIMIT 1""").fetchone():
        db.execute("DELETE FROM jobs WHERE kind='summary'")
        return
    updated = db.execute("SELECT updated FROM report").fetchone()[0]
    due = time.time() if immediate else max(time.time()+2, updated+60)
    db.execute("""INSERT INTO jobs(q,kind,due) VALUES(0,'summary',?)
                  ON CONFLICT(q,kind) DO UPDATE SET due=CASE WHEN jobs.due<excluded.due THEN jobs.due ELSE excluded.due END, tries=0""", (due,))


def suggest(db, a, b, reason):
    if a != b:
        db.execute("INSERT INTO pairs(a,b,reason) VALUES(?,?,?) ON CONFLICT DO NOTHING",
                   (min(a,b), max(a,b), reason))


def enqueue(db, q, body, enabled):
    db.execute("INSERT INTO enrichment(q,consent) VALUES(?,?)", (q,int(enabled)))
    norm = lambda s: " ".join(s.casefold().split())
    for other, text in db.execute("SELECT id,body FROM questions WHERE id!=? AND hidden=0", (q,)):
        if norm(body) == norm(text):
            suggest(db, q, other, "Exact text")
            break
    if enabled:
        for kind in ("category", "match"):
            db.execute("INSERT INTO jobs(q,kind,due) VALUES(?,?,?)", (q,kind,time.time()))
    invalidate(db, preserve=True)


def review(db, d):
    a, b = sorted([int(d["id"]), int(d.get("other", d["id"]))])
    action = d.get("action")
    groups = dict(db.execute("""SELECT q,cluster FROM enrichment JOIN questions ON id=q
                                WHERE hidden=0"""))
    if a not in groups or b not in groups:
        raise ValueError("Question unavailable")
    if action == "split" and groups[a] is not None:
        members = [q for q in groups if groups[q] == groups[a]]
        for q in members:
            if q != a:
                db.execute("INSERT INTO pairs VALUES(?,?,?, 'rejected') ON CONFLICT(a,b) DO UPDATE SET state='rejected', reason='Split'",
                           (min(q,a), max(q,a), "Split"))
        remaining = [q for q in members if q != a]
        db.execute("UPDATE enrichment SET cluster=NULL WHERE q=?", (a,))
        db.execute("UPDATE enrichment SET cluster=? WHERE cluster=?",
                   (min(remaining) if len(remaining)>1 else None, groups[a]))
    elif action in ("confirm","reject") and a != b:
        changed = db.execute("UPDATE pairs SET state=? WHERE a=? AND b=? AND state='pending'",
                             ("confirmed" if action=="confirm" else "rejected",a,b))
        if not changed.rowcount:
            raise ValueError("Already reviewed")
        if action == "confirm":
            keys = {groups[a] or a, groups[b] or b}
            members = {q for q,c in groups.items() if (c or q) in keys}
            for x,y in db.execute("SELECT a,b FROM pairs WHERE state='rejected'"):
                if x in members and y in members:
                    raise ValueError("Conflicts with a rejected match. Reject this suggestion.")
            db.executemany("UPDATE enrichment SET cluster=? WHERE q=?",
                           [(min(members),q) for q in members])
    else:
        raise ValueError("Invalid review")
    invalidate(db)


def edit_finding(db, data, field):
    raw, version = db.execute("SELECT findings,version FROM report").fetchone()
    findings = json.loads(raw)
    index = data.get("index")
    if data.get("version") != version or type(index) is not int or not 0 <= index < len(findings):
        raise ValueError("Summary changed. Refresh and try again.")
    findings[index].update(theme=field(data,"theme",100),summary=field(data,"summary",500),reviewed=True)
    db.execute("UPDATE report SET findings=?,version=version+1", (json.dumps(findings),))
    db.execute("DELETE FROM jobs WHERE kind='summary'")


def dashboard(db, rows):
    info = {q:(source,cluster,consent) for q,source,cluster,consent in
            db.execute("SELECT q,source,cluster,consent FROM enrichment")}
    jobs = list(db.execute("SELECT q,kind,tries FROM jobs"))
    pending = {q for q,_,n in jobs if n<3}
    visible = set()
    for row in rows:
        q = row["id"]
        row["source"], row["cluster"], row["eligible"] = info[q]
        row["processing"] = q in pending
        if not row["hidden"]:
            visible.add(q)
    pairs = [dict(a=a,b=b,reason=r) for a,b,r in db.execute(
        "SELECT a,b,reason FROM pairs WHERE state='pending'") if a in visible and b in visible
        and (info[a][1] or a) != (info[b][1] or b)]
    findings,updated,version = db.execute("SELECT findings,updated,version FROM report").fetchone()
    return dict(pairs=pairs, findings=json.loads(findings), updated=updated, version=version,
                failed=sum(n>=3 for _,_,n in jobs), queued=sum(n<3 for _,_,n in jobs))


def step(db, provider, categories):
    job = db.execute("""SELECT q,kind,tries FROM jobs WHERE due<=? AND tries<3
                        ORDER BY due,kind LIMIT 1""", (time.time(),)).fetchone()
    if not job:
        return False
    q, kind, tries = job
    try:
        # All network calls occur outside write transactions.
        if kind == "summary":
            revision = db.execute("SELECT version FROM report").fetchone()[0]
            rows = list(db.execute("""SELECT id,body,done,cluster,cat FROM questions
                                     JOIN enrichment ON q=id WHERE hidden=0 AND consent=1 ORDER BY id"""))
            findings = provider.summarize(rows) if rows else []
        else:
            row = db.execute("""SELECT body,revision FROM questions JOIN enrichment ON q=id
                                WHERE id=? AND hidden=0 AND consent=1""", (q,)).fetchone()
            if row is None:
                with db:
                    db.execute("DELETE FROM jobs WHERE q=?", (q,))
                return True
            body, revision = row
            if kind == "category":
                category = provider.classify(body, categories)
            else:
                items = (lambda v: db.nearest(q,v)) if hasattr(db, "nearest") else [(i,t,json.loads(v)) for i,t,v in db.execute(
                    """SELECT id,body,vector FROM questions JOIN enrichment ON q=id
                       WHERE hidden=0 AND consent=1 AND vector IS NOT NULL AND id!=?""", (q,))]
                vector, matches = provider.match(body, items)
        with db:
            if hasattr(db, "begin_write"):
                db.begin_write()
            else:
                db.execute("BEGIN IMMEDIATE")
            if kind == "summary":
                if not db.execute("UPDATE report SET findings=?,updated=?,version=version+1 WHERE version=?",
                                  (json.dumps(findings),int(time.time()),revision)).rowcount:
                    return True
                # New arrivals do not invalidate earlier evidence. Schedule the next
                # snapshot without starving the dashboard during a busy session.
                last = rows[-1]["id"] if rows else 0
                if db.execute("""SELECT 1 FROM enrichment JOIN questions ON id=q
                                 WHERE q>? AND consent=1 AND hidden=0 LIMIT 1""",(last,)).fetchone():
                    db.execute("UPDATE jobs SET due=?,tries=0 WHERE kind='summary'",(time.time()+60,))
                    return True
            else:
                current = db.execute("""SELECT revision,source FROM enrichment JOIN questions ON id=q
                                        WHERE q=? AND hidden=0""", (q,)).fetchone()
                if not current or current[0] != revision:
                    return True
                if kind == "category" and current[1] != "Moderator":
                    db.execute("UPDATE questions SET cat=? WHERE id=?", (category,q))
                    db.execute("UPDATE enrichment SET source='AI' WHERE q=?", (q,))
                    invalidate(db, preserve=True)
                elif kind == "match":
                    db.execute("UPDATE enrichment SET vector=? WHERE q=?", (json.dumps(vector),q))
                    for other in matches:
                        if db.execute("SELECT 1 FROM questions WHERE id=? AND hidden=0", (other,)).fetchone():
                            suggest(db,q,other,"AI similarity")
            db.execute("DELETE FROM jobs WHERE q=? AND kind=?", (q,kind))
    except Exception as exc:
        logging.warning("Relay %s job failed (%s)",kind,type(exc).__name__)
        with db:
            db.execute("UPDATE jobs SET tries=tries+1,due=? WHERE q=? AND kind=?",
                       (time.time()+5*2**tries,q,kind))
    return True


def run(path, provider, categories):
    with closing(sqlite3.connect(path, timeout=8)) as db:
        db.row_factory = sqlite3.Row
        while True:
            try:
                if not step(db, provider, categories):
                    time.sleep(0.8)
            except sqlite3.Error:
                logging.warning("Worker database unavailable")
                time.sleep(2)
