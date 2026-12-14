import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import threading
import time
from collections import deque
from contextlib import closing
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit, parse_qs

VERIFIER = Path(os.environ.get('HOMETRICS_VERIFIER', '/verifier'))
SALT, HASH = [bytes.fromhex(x) for x in VERIFIER.read_text().strip().split(':')]
SITE = {p.name: p.read_bytes() for p in Path('/site').iterdir() if p.is_file()}
COOKIE = '__Host-hometrics'
PUBLIC_HOST = os.environ.get('HOMETRICS_HOST', 'hometrics.deydey.web.id').lower().rstrip('.')
PORTABLE = os.environ.get('HOMETRICS_PORTABLE') == '1'
LIFE = 12*3600
sessions = {}
failed = deque()
lock = threading.Lock()
query_lock = threading.BoundedSemaphore(2)


# Translate both existing and incoming recorder events without rewriting the journal.
EVENT_TEXT = {
    'Kehabisan memori': 'Out of memory',
    'Kernel tidak merespons': 'Kernel unresponsive',
    'Kesalahan hardware': 'Hardware error',
    'Gangguan I/O atau NVMe': 'I/O or NVMe error',
    'Peringatan suhu': 'Temperature warning',
    'Kegagalan kernel': 'Kernel failure',
    'Link jaringan terputus': 'Network link down',
    'Masuk suspend': 'Entering sleep mode',
    'Keluar dari suspend': 'Resumed from sleep',
    'Boot Linux': 'Linux boot',
    'Kernel · cek journalctl -k pada menit ini': 'Kernel · Check journalctl -k at this time.',
    'Error kernel': 'Kernel error',
    'Detail tersedia di journalctl -k': 'See journalctl -k for details.',
    'Journal ditutup tidak normal': 'Unclean journal shutdown',
    'Terdeteksi saat boot, bukan bukti penyebab reset.': 'Detected at boot. The cause of the reset is unknown.',
    'Watchdog hardware aktif': 'Hardware watchdog enabled',
    'Shutdown dimulai': 'Shutdown started',
    'systemd · diringkas per jam': 'systemd · Grouped by hour',
    'Pemeriksaan lokal tunnel': 'Local tunnel health check',
    'Peringatan SMART': 'SMART warning',
    'Cek journalctl -u smartd': 'Check journalctl -u smartd.',
    'Pencatat aktif': 'Recorder started',
    'Sampel setiap 15 detik': 'Sampling every 15 seconds',
    'Boot berubah': 'New boot detected',
    'Jeda pencatatan': 'Recording gap',
    'Suhu CPU ≥ 90°C': 'CPU temperature ≥ 90°C',
    'NVMe sibuk ≥ 95%': 'NVMe busy ≥ 95%',
    'Watchdog tidak terpantau': 'Watchdog status unavailable',
    'Ambang sampel terlewati · diringkas per 10 menit': 'Threshold reached · Grouped in 10-minute intervals',
}


def english_event(row):
    event = dict(row)
    title, detail = event['title'], event['detail']
    if title in EVENT_TEXT:
        event['title'] = EVENT_TEXT[title]
    elif title.startswith('Jaringan: '):
        event['title'] = title.replace('Jaringan: ', 'Network: ', 1)
    else:
        for suffix, label in [(' gagal', ' failed'), (' aktif', ' started'), (' berhenti', ' stopped'),
                              (' tidak siap', ' not ready'), (' siap', ' ready')]:
            if title.endswith(suffix):
                event['title'] = title.removesuffix(suffix) + label
                break
    gap = ' detik sejak sampel terakhir. Penyebab belum diketahui.'
    if detail.endswith(gap):
        event['detail'] = detail.removesuffix(gap) + ' seconds since the last sample. Cause unknown.'
    else:
        event['detail'] = EVENT_TEXT.get(detail, detail)
    return event


def data(q):
    now=int(time.time())
    window = int(q.get('span',['3600'])[0])
    if window not in (900,3600,21600,86400,604800,1209600): raise ValueError
    end = min(now,int(q.get('end',[now])[0]))
    cutoff = now - 14*86400
    if end <= cutoff: raise ValueError
    start = max(cutoff, end-window)
    step = max(15,window//480)
    with closing(sqlite3.connect('file:/data/stats.db?mode=ro',uri=True,timeout=2)) as db:
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA temp_store=MEMORY')
        db.execute('PRAGMA cache_size=-2048')
        last=db.execute('SELECT * FROM sample WHERE t<=? ORDER BY t DESC LIMIT 1',(end,)).fetchone()
        points=[]
        if step==15:
            rows=db.execute('SELECT t,cpu,100.0*ram/total,100.0*root/rootmax,100.0*home/homemax,busy,temp,wait,rd,wr,blocked,boot FROM sample WHERE t BETWEEN ? AND ? ORDER BY t',(start,end))
        else:
            rows=db.execute('''SELECT max(t),max(cpu),max(100.0*ram/total),max(100.0*root/rootmax),
                  max(100.0*home/homemax),max(busy),max(temp),max(wait),max(rd),max(wr),max(blocked),boot
                  FROM sample WHERE t BETWEEN ? AND ? GROUP BY t/?,boot ORDER BY max(t)''',(start,end,step))
        boot=None
        for r in rows:
            points.append([round(n,2) if isinstance(n,float) else n for n in r[:-1]]+[int(boot!=r[-1])])
            boot=r[-1]
        events=db.execute('SELECT * FROM event WHERE t BETWEEN ? AND ? ORDER BY t DESC LIMIT 201',(start,end)).fetchall()
        return dict(start=start,end=end,now=now,step=step,portable=PORTABLE,
                    device=os.environ.get('HOMETRICS_DEVICE','nvme0n1'),
                    last=dict(last) if last and last['t']>=start else None,
                    points=points,events=[english_event(e) for e in events[:200]],more=len(events)>200)

class Web(BaseHTTPRequestHandler):
    server_version='HOMEtrics'
    sys_version=''
    def log_message(self,*args): pass

    def setup(self):
        self.request.settimeout(6)
        super().setup()

    def reply(self,code,body=b'',mime='text/plain',cookie=None):
        self.send_response(code)
        self.send_header('Content-Type',mime+'; charset=utf-8')
        self.send_header('Cache-Control','private, no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('X-Frame-Options','DENY')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('Content-Security-Policy',"default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        self.send_header('Strict-Transport-Security','max-age=86400')
        if cookie is not None:
            self.send_header('Set-Cookie',f'{COOKIE}={cookie}; Path=/; Secure; HttpOnly; SameSite=Strict; Max-Age={LIFE if cookie else 0}')
        self.send_header('Content-Length',str(len(body)))
        self.end_headers()
        if body and self.command!='HEAD': self.wfile.write(body)

    def token(self):
        try: return SimpleCookie(self.headers.get('Cookie',''))[COOKIE].value
        except Exception: return ''

    def needs_redirect(self):
        host = self.headers.get('Host', '').split(':')[0].lower().rstrip('.')
        return bool(PUBLIC_HOST) and host == PUBLIC_HOST and self.headers.get('X-Forwarded-Proto') != 'https'

    def do_POST(self):
        if self.needs_redirect(): return self.reply(403)
        if self.headers.get('X-Panel')!='1' or self.headers.get('Content-Type')!='application/json': return self.reply(403)
        if self.path=='/logout':
            with lock: sessions.pop(self.token(),None)
            return self.reply(204,cookie='')
        if self.path!='/login': return self.reply(404)
        try:
            n=int(self.headers.get('Content-Length','0'))
            if not 0<n<=512: return self.reply(400)
            password=json.loads(self.rfile.read(n))['password'].encode()
        except (ValueError,KeyError,AttributeError,TypeError): return self.reply(400)
        now=time.monotonic()
        with lock:
            while failed and failed[0]<now-60: failed.popleft()
            if len(failed)>=8: return self.reply(429)
            failed.append(now)
            for key in list(sessions):
                if sessions[key]<now: del sessions[key]
        if not hmac.compare_digest(hashlib.pbkdf2_hmac('sha256',password,SALT,600000),HASH): return self.reply(401)
        token=secrets.token_urlsafe(32)
        with lock:
            if len(sessions)>=32: sessions.pop(next(iter(sessions)))
            sessions[token]=now+LIFE
        self.reply(204,cookie=token)

    def do_GET(self):
        if self.needs_redirect():
            self.send_response(308)
            self.send_header('Location', f'https://{PUBLIC_HOST}/')
            self.send_header('Content-Length','0')
            self.end_headers()
            return
        try: u=urlsplit(self.path)
        except ValueError: return self.reply(400)
        if u.path in ('/favicon.svg', '/favicon.ico'):
            return self.reply(200, SITE['favicon.svg'], 'image/svg+xml')
        if u.path in ('/','/style.css','/app.js'):
            name=u.path[1:] or 'index.html'
            return self.reply(200,SITE[name],{'index.html':'text/html','style.css':'text/css','app.js':'text/javascript'}[name])
        if u.path!='/api': return self.reply(404)
        if sessions.get(self.token(),0)<=time.monotonic(): return self.reply(401)
        if not query_lock.acquire(False): return self.reply(503)
        try:
            body=json.dumps(data(parse_qs(u.query,max_num_fields=4)),separators=(',',':')).encode()
        except (ValueError,OverflowError): return self.reply(400)
        except sqlite3.Error: return self.reply(503)
        finally: query_lock.release()
        self.reply(200,body,'application/json')
    do_HEAD=do_GET

ThreadingHTTPServer(('0.0.0.0',8080),Web).serve_forever()
