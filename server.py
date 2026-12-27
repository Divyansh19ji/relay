"""Relay - one conference per database. Python 3.10+."""
import intelligence
import collections, json, os, re, secrets, socket, sqlite3, sys, threading, time, webbrowser
from contextlib import closing
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit
try:
    import segno
except ImportError:
    segno = None

AI = None
ROOT = Path(__file__).resolve().parent
DB = os.getenv('RELAY_DB', str(ROOT / 'conference.sqlite'))
KEY = os.getenv('RELAY_KEY') or secrets.token_urlsafe(32)
RULES = {
    'Resources': 'slide slides deck recording replay handout download material materials resources pdf notes transcript link recorded recordings',
    'Technical help': 'audio mic microphone camera hear sound video disconnected lag buffering login frozen stream mute volume glitch connect',
    'Tickets & access': 'ticket tickets certificate certificates certification register registration refund price pricing fee discount cost pass access attendance credits',
    'Schedule': 'schedule agenda when time break start starts end ends lunch timezone duration session timing next',
    'Venue & travel': 'venue parking hall room shuttle hotel food wifi directions location entrance accessibility transport airport',
    'Networking': 'network networking connect contact meet meetup linkedin community booth exchange sponsor sponsors',
    'Session content': 'speaker speakers explain example examples presentation keynote workshop topic panel research strategy implement implementation data case demo tools practice apply talk'
}
CATS = [*RULES, 'General']
STOP = set(("a an and any are as at be been by can could did do does for from get give has have how i if in into is it its me more my of on or our please share should so some that the their there these they this to us was we what when where which who why will with would you your about after all also available conference event today here like may see want need one just s t").split())
def words(s):
    return re.findall(r"[^\W_]+",s.casefold())
def classify(s):
    tokens=set(words(s))
    scores={k:len(tokens.intersection(v.split())) for k,v in RULES.items()}
    return max(scores,key=scores.get) if any(scores.values()) else 'General'

def setup():
    with closing(sqlite3.connect(DB)) as db, db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS questions(id INTEGER PRIMARY KEY,body TEXT,name TEXT,mode TEXT,cat TEXT,created INTEGER,answer TEXT DEFAULT '',done INTEGER DEFAULT 0,hidden INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS votes(q INTEGER,visitor TEXT,PRIMARY KEY(q,visitor));
        CREATE TABLE IF NOT EXISTS settings(id INTEGER PRIMARY KEY,title TEXT,paused INTEGER);
        INSERT OR IGNORE INTO settings VALUES(1,'Conference Q&A',0);
        """)
        intelligence.setup(db)

def field(data,key,n,required=True):
    v=data.get(key,'')
    if not isinstance(v,str) or len(v)>n or (required and not v.strip()):
        raise ValueError('Check '+key+' and try again.')
    return v.strip()

limits=collections.defaultdict(collections.deque)
lock=threading.Lock()
def throttle(ip):
    with lock:
        now=time.monotonic()
        q=limits[ip]
        while q and q[0]<now-60: q.popleft()
        if len(q)>=120: raise ValueError('Too many requests. Try again in a minute.')
        q.append(now)

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args): pass
    def send(self,data,kind='application/json',status=200):
        if kind=='application/json': data=json.dumps(data).encode()
        self.send_response(status)
        self.send_header('Content-Type',kind+'; charset=utf-8')
        self.send_header('Cache-Control','no-store')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('X-Content-Type-Options','nosniff')
        if self.path.startswith('/host'): self.send_header('X-Frame-Options','DENY')
        self.send_header('Content-Length',str(len(data)))
        self.end_headers()
        self.wfile.write(data)
    def do_GET(self):
        path=urlsplit(self.path).path
        if path in ('/','/host','/embed'):
            return self.send((ROOT/'index.html').read_bytes(),'text/html')
        if path=='/qr' and segno:
            import io
            b=io.BytesIO()
            segno.make(PUBLIC,micro=False).save(b,kind='svg',scale=6)
            return self.send(b.getvalue(),'image/svg+xml')
        self.send({},status=404)
    def do_POST(self):
        try:
            if self.path!='/api' or self.headers.get_content_type()!='application/json':
                return self.send({},status=400)
            size=int(self.headers.get('Content-Length','0'))
            if not 0<size<=16384: raise ValueError('Invalid size')
            data=json.loads(self.rfile.read(size))
            if not isinstance(data,dict): raise ValueError('Invalid request')
            host=secrets.compare_digest(self.headers.get('Authorization','').encode(),('Bearer '+KEY).encode())
            with closing(sqlite3.connect(DB,timeout=8)) as db, db:
                db.row_factory=sqlite3.Row
                out=self.api(db,data,host)
            self.send(out)
        except (ValueError,TypeError,OverflowError) as err:
            self.send({'error':str(err)},status=400)
        except sqlite3.Error:
            self.send({'error':'Database busy. Please retry.'},status=503)
    def api(self,db,d,host):
        op=d.get('op')
        visitor=field(d,'visitor',80)
        if op!='read':
            throttle(self.client_address[0])
            db.execute('BEGIN IMMEDIATE')
        else:
            db.execute('BEGIN')
        return dispatch(db,d,host,AI is not None,PUBLIC)


def dispatch(db,d,host,enabled,public_url):
    op=d.get('op')
    visitor=field(d,'visitor',80)
    settings=dict(db.execute('SELECT title,paused FROM settings').fetchone())
    if op=='read':
        rows=[dict(r) for r in db.execute("""SELECT questions.*,count(v.q) votes,coalesce(max(CASE WHEN v.visitor=? THEN 1 ELSE 0 END),0) voted
            FROM questions LEFT JOIN votes v ON v.q=id WHERE hidden=0 OR ? GROUP BY id ORDER BY id DESC""",(visitor,host))]
        result=dict(**settings,rows=rows,cats=CATS,host=host,ai=enabled)
        if host:
            result.update(intelligence.dashboard(db,rows))
            counts=collections.Counter()
            for r in rows:
                if not r['hidden']:
                    counts.update(sorted({w for w in words(r['body']) if len(w)>2 and w not in STOP}))
            result.update(topics=[(w,n) for w,n in counts.most_common(8) if n>1],url=public_url,qr=bool(segno))
        return result
    if op in ('ask','vote') and settings['paused']: raise ValueError('Questions and voting are paused.')
    if op=='ask':
        body=field(d,'body',500)
        mode=field(d,'mode',12)
        if mode not in ('In person','Virtual'): raise ValueError('Select attendance type.')
        if enabled and d.get('aiNotice') is not True:
            raise ValueError('Refresh to review the AI processing notice.')
        inserted=db.execute('INSERT INTO questions(body,name,mode,cat,created) VALUES(?,?,?,?,?) RETURNING id',(body,field(d,'name',45,False) or 'Anonymous',mode,classify(body),int(time.time())))
        intelligence.enqueue(db,inserted.fetchone()[0],body,enabled)
    elif op=='vote':
        q=int(d.get('id'))
        if not db.execute('SELECT id FROM questions WHERE id=? AND hidden=0',(q,)).fetchone(): raise ValueError('Question unavailable.')
        if d.get('on'): db.execute('INSERT INTO votes VALUES(?,?) ON CONFLICT DO NOTHING',(q,visitor))
        else: db.execute('DELETE FROM votes WHERE q=? AND visitor=?',(q,visitor))
    elif not host: raise ValueError('Open the private organizer link from the server window.')
    elif op=='settings':
        db.execute('UPDATE settings SET title=?,paused=?',(field(d,'title',80),int(bool(d.get('paused')))))
        if d.get('paused'):
            intelligence.invalidate(db,immediate=True)
    elif op=='review':
        intelligence.review(db,d)
    elif op=='retry' and enabled:
        db.execute("UPDATE jobs SET tries=0,due=0 WHERE tries>=3")
    elif op=='summary' and enabled:
        intelligence.invalidate(db,immediate=True)
    elif op=='group_answer':
        ids=d.get('ids')
        if not isinstance(ids,list) or not ids or len(ids)>500 or any(type(i) is not int for i in ids):
            raise ValueError('Select questions in a confirmed group.')
        cluster=int(d.get('cluster'))
        members={r[0] for r in db.execute(
            'SELECT q FROM enrichment JOIN questions ON q=id WHERE cluster=? AND hidden=0',(cluster,))}
        if not set(ids)<=members:
            raise ValueError('Group changed. Refresh and select again.')
        answer=field(d,'answer',1200,False)
        db.executemany('UPDATE questions SET done=1,answer=? WHERE id=?',[(answer,q) for q in set(ids)])
        intelligence.invalidate(db)
    elif op=='edit_finding':
        intelligence.edit_finding(db,d,field)
    elif op=='edit':
        q=int(d.get('id'))
        if not db.execute("SELECT 1 FROM questions WHERE id=?",(q,)).fetchone():
            raise ValueError("Unknown question")
        if d.get('cat') in CATS:
            db.execute('UPDATE questions SET cat=? WHERE id=?',(d['cat'],q))
            db.execute("UPDATE enrichment SET source='Moderator' WHERE q=?", (q,))
            db.execute("DELETE FROM jobs WHERE q=? AND kind='category'",(q,))
        if 'hidden' in d:
            if d['hidden']:
                if db.execute('SELECT 1 FROM enrichment WHERE q=? AND cluster IS NOT NULL',(q,)).fetchone():
                    intelligence.review(db,dict(action='split',id=q))
                db.execute("DELETE FROM jobs WHERE q=?", (q,))
            else:
                eligible=db.execute("SELECT consent,source FROM enrichment WHERE q=?", (q,)).fetchone()
                if eligible and eligible[0]:
                    for kind in (['match'] if eligible[1]=='Moderator' else ['match','category']):
                        db.execute('INSERT INTO jobs(q,kind,due) VALUES(?,?,0) ON CONFLICT DO NOTHING', (q,kind))
            db.execute('UPDATE enrichment SET revision=revision+1 WHERE q=?',(q,))
            db.execute('UPDATE questions SET hidden=? WHERE id=?',(int(bool(d['hidden'])),q))
        if 'done' in d: db.execute('UPDATE questions SET done=?,answer=? WHERE id=?',(int(bool(d['done'])),field(d,'answer',1200,False),q))
        intelligence.invalidate(db)
    else: raise ValueError('Unknown action')
    return {'ok':True}

if __name__=='__main__':
    port=int(os.getenv('PORT','8765'))
    lan='--lan' in sys.argv
    ip='127.0.0.1'
    if lan:
        ips=socket.gethostbyname_ex(socket.gethostname())[2]
        ip=next((i for i in ips if i.startswith(('192.168.','10.'))),ips[0])
    PUBLIC=os.getenv('RELAY_URL',f'http://{ip}:{port}').rstrip('/')+'/'
    setup()
    server=ThreadingHTTPServer(('0.0.0.0' if lan else '127.0.0.1',port),Handler)
    if os.getenv('RELAY_AI')=='1':
        if os.getenv('OPENAI_API_KEY'):
            from provider import Provider
            AI=Provider()
            threading.Thread(target=intelligence.run,args=(DB,AI,CATS),daemon=True).start()
        else:
            print('AI unavailable: OPENAI_API_KEY missing. Using local mode.')
    link=f'http://127.0.0.1:{port}/host#'+KEY
    print('Organizer (private):',link,'\nAttendees:',PUBLIC,'\nKeep this window open. Ctrl+C stops Relay.',flush=True)
    if '--open' in sys.argv: webbrowser.open(link)
    try: server.serve_forever()
    except KeyboardInterrupt: pass
