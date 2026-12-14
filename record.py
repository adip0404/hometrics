"""HOMEtrics host sampler. No network, no raw journal messages in the database."""
import ctypes as C
import json
import os
from pathlib import Path
import re
import sqlite3
import time

STEP = 15
DAY = 86400
DEVICE = os.environ.get('HOMETRICS_DEVICE', 'nvme0n1')
BOOT = Path('/proc/sys/kernel/random/boot_id').read_text().strip()
DB = sqlite3.connect('/data/stats.db', timeout=5)
DB.executescript('''
PRAGMA journal_mode=DELETE;
PRAGMA synchronous=FULL;
PRAGMA cache_size=-2048;
CREATE TABLE IF NOT EXISTS sample(t INTEGER PRIMARY KEY, boot TEXT, uptime INTEGER,
 cpu REAL, wait REAL, temp REAL, ram INTEGER, total INTEGER, swap INTEGER,
 root INTEGER, rootmax INTEGER, home INTEGER, homemax INTEGER, busy REAL,
 rd REAL, wr REAL, blocked INTEGER, watchdog INTEGER, journal INTEGER);
CREATE TABLE IF NOT EXISTS event(t INTEGER, kind TEXT, title TEXT, detail TEXT,
 PRIMARY KEY(t,kind,title));
CREATE TABLE IF NOT EXISTS state(key TEXT PRIMARY KEY,val TEXT);
''')

def read(name):
    return Path(name).read_text().strip()

def disk(path):
    if not Path(path).exists():
        return None, None
    fs = os.statvfs(path)
    return tuple(round(n * fs.f_frsize / 2**20) for n in (fs.f_blocks-fs.f_bfree, fs.f_blocks))

def event(t, kind, title, detail='', interval=0):
    if interval and DB.execute('SELECT 1 FROM event WHERE title=? AND t BETWEEN ? AND ? LIMIT 1',
                               (title, t-interval, t)).fetchone():
        return
    DB.execute('INSERT OR IGNORE INTO event VALUES(?,?,?,?)', (t,kind,title,detail))

def get(key, default=''):
    row = DB.execute('SELECT val FROM state WHERE key=?', (key,)).fetchone()
    return row[0] if row else default

def put(key, val):
    DB.execute('INSERT OR REPLACE INTO state VALUES(?,?)', (key,str(val)))

# Read only selected event types from journald. Never export messages, URLs or command lines.
RULES = [
    ('out of memory|oom-kill|killed process', 'Kehabisan memori'),
    ('soft lockup|hard lockup|blocked for more than|rcu.*stall', 'Kernel tidak merespons'),
    ('hardware error|machine check:|edac.*error', 'Kesalahan hardware'),
    ('i/o error|nvme.*(timeout|reset|abort)|xfs.*(corrupt|error)', 'Gangguan I/O atau NVMe'),
    ('thermal thrott|critical temperature|temperature above', 'Peringatan suhu'),
    ('kernel panic|general protection fault|bug: unable', 'Kegagalan kernel'),
    ('link is down|link becomes not ready', 'Link jaringan terputus'),
    ('pm: suspend entry', 'Masuk suspend'), ('pm: suspend exit','Keluar dari suspend')]

def classify(t, src, msg, unit, priority):
    if src == 'kernel':
        if msg.startswith('Linux version '):
            event(t, 'host', 'Boot Linux', 'Kernel '+msg.split()[2][:60])
        for pattern, label in RULES:
            if re.search(pattern, msg, re.I):
                event(t,'warn', label, 'Kernel · cek journalctl -k pada menit ini', 90)
                break
        else:
            if priority in ('0','1','2','3'):
                event(t,'warn','Error kernel','Detail tersedia di journalctl -k',300)
    elif src == 'systemd-journald' and 'system.journal' in msg and 'uncleanly' in msg:
        event(t,'warn','Journal ditutup tidak normal','Terdeteksi saat boot, bukan bukti penyebab reset.',300)
    elif src == 'systemd':
        if 'Watchdog running with a hardware timeout' in msg:
            event(t,'host','Watchdog hardware aktif','systemd')
        elif 'Reached target' in msg and 'System Shutdown' in msg:
            event(t,'host','Shutdown dimulai','systemd')
        elif m := re.match(r'([\w@.-]{1,60}\.service): Failed with result',msg):
            event(t,'warn',m[1]+' gagal','systemd · diringkas per jam',3600)
        elif re.match(r'(Started|Stopped) (cloudflared(-portfolio)?|docker|cctv-rec|NetworkManager)\.service',msg):
            action, name = msg.split()[:2]
            event(t,'host',name+(' aktif' if action=='Started' else ' berhenti'),'systemd')
    elif src == 'pc42-tunnel-watch':
        try:
            units = json.loads(msg)['units']
            for name in ('cloudflared','cloudflared-portfolio'):
                if name not in units: continue
                ok = units[name].get('ready') == 200
                if get(name) != str(ok):
                    event(t,'host' if ok else 'warn',name+(' siap' if ok else ' tidak siap'),'Pemeriksaan lokal tunnel')
                    put(name,ok)
        except (ValueError,KeyError,TypeError,AttributeError):
            pass
    elif src == 'NetworkManager' and 'state is now' in msg:
        for state in ('CONNECTED_GLOBAL','DISCONNECTED','ASLEEP','CONNECTED_LOCAL'):
            if msg.strip().endswith(state):
                event(t,'host' if state=='CONNECTED_GLOBAL' else 'warn','Jaringan: '+state,'NetworkManager',60)
    elif src == 'smartd' and priority in ('0','1','2','3','4'):
        event(t,'warn','Peringatan SMART','Cek journalctl -u smartd',600)

class Journal:
    def __init__(self):
        self.lib = C.CDLL('libsystemd.so.0')
        self.j = C.c_void_p()
        self.lib.sd_journal_open_directory(C.byref(self.j),b'/journal',0)
        if not self.j: raise RuntimeError('journal open failed')
        for name in ('kernel','systemd','systemd-journald','NetworkManager','smartd','pc42-tunnel-watch'):
            key = ('SYSLOG_IDENTIFIER='+name).encode()
            assert self.lib.sd_journal_add_match(self.j,key,C.c_size_t(len(key))) == 0
        self.start = int(get('journal_us', int((time.time()-DAY)*1e6)))
        self.lib.sd_journal_seek_realtime_usec(self.j,C.c_uint64(self.start+1))

    def field(self, name):
        ptr, length = C.c_void_p(), C.c_size_t()
        if self.lib.sd_journal_get_data(self.j,name,C.byref(ptr),C.byref(length)) < 0: return ''
        return C.string_at(ptr,min(length.value,8192)).split(b'=',1)[-1].decode(errors='replace')

    def poll(self):
        if self.lib.sd_journal_process(self.j)<0: raise RuntimeError('journal process failed')
        stamp = C.c_uint64()
        for _ in range(4000):
            n = self.lib.sd_journal_next(self.j)
            if n < 0: raise RuntimeError('journal next failed')
            if not n: break
            if self.lib.sd_journal_get_realtime_usec(self.j,C.byref(stamp)) < 0: continue
            if stamp.value <= self.start: continue
            classify(stamp.value//1000000,self.field(b'SYSLOG_IDENTIFIER'),self.field(b'MESSAGE'),
                     self.field(b'_SYSTEMD_UNIT'),self.field(b'PRIORITY'))
        if stamp.value>self.start:
            self.start = stamp.value
            put('journal_us', self.start)
        return int(self.start > (time.time()-300)*1e6)

def counters():
    lines = read('/proc/stat').splitlines()
    ticks = list(map(int, lines[0].split()[1:9]))
    blocked = next(int(x.split()[1]) for x in lines if x.startswith('procs_blocked '))
    io = next((list(map(int,l.split()[3:])) for l in read('/proc/diskstats').splitlines()
               if l.split()[2]==DEVICE), None)
    return time.monotonic(),ticks,io,blocked

def measure(old,new):
    dt = new[0]-old[0]
    delta = [b-a for a,b in zip(old[1],new[1])]
    total = max(sum(delta),1)
    pct = lambda n: round(max(0,min(100,n)),2)
    cpu,wait = pct(100*(total-delta[3]-delta[4])/total),pct(100*delta[4]/total)
    busy=rd=wr=None
    if old[2] and new[2]:
        diff = [b-a for a,b in zip(old[2],new[2])]
        busy = pct(diff[9]/(dt*10))
        rd,wr = (round(max(0,diff[k])/2048/dt,3) for k in (2,6))
    temp=None
    for hw in Path('/sys/class/hwmon').glob('hwmon*'):
        try:
            if read(hw/'name') in ('k10temp', 'coretemp', 'cpu_thermal'):
                value = round(int(read(hw/'temp1_input'))/1000,1)
                temp = value if temp is None else max(temp, value)
        except (OSError, ValueError): pass
    m = {l.split(':')[0]:int(l.split()[1]) for l in read('/proc/meminfo').splitlines()}
    ram,cap,swap = (round(n/1024) for n in (m['MemTotal']-m['MemAvailable'],m['MemTotal'],m['SwapTotal']-m['SwapFree']))
    try:
        wd = int(read('/sys/class/watchdog/watchdog0/timeout')) if read('/sys/class/watchdog/watchdog0/state')=='active' else 0
    except OSError: wd=None
    return (cpu,wait,temp,ram,cap,swap,*disk('/rootfs'),*disk('/data'),busy,rd,wr,new[3],wd)

def main():
    old=counters()
    journal=Journal() if Path('/journal').is_dir() else None
    time.sleep(1)
    first=True
    while True:
        now=int(time.time())
        new=counters()
        metrics=measure(old,new)
        old=new
        uptime=int(float(read('/proc/uptime').split()[0]))
        with DB:
            prev=DB.execute('SELECT t,boot FROM sample ORDER BY t DESC LIMIT 1').fetchone()
            if first: event(now,'host','Pencatat aktif','Sampel setiap 15 detik')
            if prev and (now-prev[0]>45 or prev[1]!=BOOT):
                event(now,'warn','Boot berubah' if prev[1]!=BOOT else 'Jeda pencatatan',
                      f'{now-prev[0]} detik sejak sampel terakhir. Penyebab belum diketahui.')
            ok=journal.poll() if journal else None
            DB.execute('INSERT OR REPLACE INTO sample VALUES('+','.join('?'*19)+')',(now,BOOT,uptime,*metrics,ok))
            cpu,wait,temp,ram,cap,swap,root,rmax,home,hmax,busy,rd,wr,blocked,wd=metrics
            for active,label in [(cpu>=95,'CPU ≥ 95%'),(wait>=20,'I/O wait ≥ 20%'),
                                 (ram>=cap*.9,'RAM ≥ 90%'),((temp or 0)>=90,'Suhu CPU ≥ 90°C'),
                                 (rmax and root>=rmax*.9,'Disk / ≥ 90%'),(home>=hmax*.9,'Data storage ≥ 90%'),
                                 ((busy or 0)>=95,'Disk busy ≥ 95%'),(wd==0,'Watchdog tidak terpantau')]:
                if active: event(now,'warn',label,'Ambang sampel terlewati · diringkas per 10 menit',600)
            # Both tables are indexed by time. Purge in the existing sample transaction.
            cutoff = now - 14*DAY
            DB.execute('DELETE FROM sample WHERE t<?', (cutoff,))
            DB.execute('DELETE FROM event WHERE t<?', (cutoff,))
        first=False
        time.sleep(max(1,STEP-(time.monotonic()-new[0])))

if __name__=='__main__': main()
