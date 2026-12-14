#!/usr/bin/python3 -I
"""Reset password lokal HOMEtrics. Jalankan sebagai pemilik project, tanpa sudo."""
import fcntl
import getpass
import hashlib
import hmac
import http.client
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import time
import warnings

PROJECT = Path(__file__).resolve().parent
CONFIG = Path.home() / '.config/hometrics'
VERIFIER = CONFIG / 'verifier'
LEGACY = CONFIG / 'password'


def digest(password, salt):
    return hashlib.pbkdf2_hmac('sha256', password.encode(), salt, 600000)


def replace_verifier(data):
    # Same filesystem for atomic rename, even if /tmp is a separate mount.
    temp = Path(subprocess.check_output(['mktemp', '-d', str(CONFIG / '.reset.XXXXXXXX')], text=True).strip())
    staged = temp / 'verifier'
    try:
        with staged.open('xb') as out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        staged.replace(VERIFIER)
    finally:
        staged.unlink(missing_ok=True)
        temp.rmdir()


def recreate():
    # A file bind mount must follow the new inode. Never restart the recorder.
    subprocess.run(['docker', 'compose', '-f', str(PROJECT / 'compose.yaml'), 'up', '-d',
                    '--no-deps', '--force-recreate', 'web'], cwd=PROJECT, check=True, timeout=90)


def verify_login(body):
    for _ in range(25):
        conn = http.client.HTTPConnection('127.0.0.1', 18044, timeout=4)
        try:
            headers = {'Content-Type': 'application/json', 'X-Panel': '1'}
            conn.request('POST', '/login', body, headers)
            response = conn.getresponse()
            response.read()
            cookie = response.getheader('Set-Cookie', '').split(';')[0]
            if response.status != 204 or not cookie:
                raise RuntimeError(f'Login ditolak (HTTP {response.status}).')
            conn.request('POST', '/logout', b'{}', {**headers, 'Cookie': cookie})
            if conn.getresponse().status != 204:
                raise RuntimeError('Gagal menutup sesi uji.')
            return
        except (OSError, http.client.HTTPException):
            time.sleep(0.5)
        finally:
            conn.close()
    raise RuntimeError('Dashboard tidak merespons.')


def main():
    os.umask(0o077)
    if os.getuid() != PROJECT.stat().st_uid or os.getuid() == 0:
        sys.exit('Jalankan sebagai pemilik project, tanpa sudo.')
    if len(sys.argv) != 1 or not sys.stdin.isatty():
        sys.exit('Jalankan langsung di terminal tanpa argumen. Jangan tulis password di perintah.')
    warnings.simplefilter('error', getpass.GetPassWarning)
    lock = os.open(CONFIG, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        sys.exit('Penggantian password sedang berjalan di terminal lain.')
    old = VERIFIER.read_bytes()
    salt, expected = [bytes.fromhex(v) for v in old.decode().strip().split(':')]
    print('HOMEtrics · Password baru 8–128 karakter. Input disembunyikan.')
    print('Semua sesi dashboard akan keluar. Simpan password baru di pengelola sandi.')
    password = getpass.getpass('Password baru: ')
    body = json.dumps({'password': password}, ensure_ascii=False).encode()
    if not 8 <= len(password.encode('utf-16-le')) // 2 <= 128 or not password.strip() or len(body) > 512:
        sys.exit('Panjang tidak sesuai atau hanya berisi spasi. Tidak ada perubahan.')
    if password != getpass.getpass('Ulangi password baru: '):
        sys.exit('Password tidak cocok. Tidak ada perubahan.')
    if hmac.compare_digest(digest(password, salt), expected):
        sys.exit('Password sama dengan yang lama. Tidak ada perubahan.')
    new_salt = secrets.token_bytes(16)
    new = (new_salt.hex() + ':' + digest(password, new_salt).hex()).encode()
    subprocess.run(['docker', 'compose', 'config', '-q'], cwd=PROJECT, check=True)
    try:
        replace_verifier(new)
        recreate()
        verify_login(body)
    except (Exception, KeyboardInterrupt) as err:
        print(f'Perubahan gagal: {err}. Memulihkan konfigurasi lama...', file=sys.stderr)
        try:
            replace_verifier(old)
            recreate()
        except (Exception, KeyboardInterrupt):
            sys.exit('Pemulihan tidak selesai. Periksa verifier dan docker compose ps sebelum login.')
        sys.exit('Konfigurasi password lama dikembalikan.')
    print('Password baru berhasil diuji. Login kembali di https://hometrics.deydey.web.id')
    # Remove only the matching bootstrap password, never store the new password in plaintext.
    try:
        if LEGACY.is_file() and not LEGACY.is_symlink():
            if hmac.compare_digest(digest(LEGACY.read_text().rstrip('\n'), salt), expected):
                LEGACY.unlink()
            else:
                print(f'File {LEGACY} berbeda dari password lama dan tidak diubah.')
    except (OSError, UnicodeError):
        print(f'Periksa file sandi lama yang belum dibersihkan: {LEGACY}', file=sys.stderr)


if __name__ == '__main__':
    try:
        main()
    except (EOFError, KeyboardInterrupt, getpass.GetPassWarning):
        sys.exit('Dibatalkan.')
    except (OSError, subprocess.SubprocessError, ValueError) as err:
        sys.exit(f'Gagal: {err}')
