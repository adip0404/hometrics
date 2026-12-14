"""Interactive password setup for the portable Docker image only."""
import fcntl
import getpass
import hashlib
import json
import os
from pathlib import Path
import secrets
import sys
import warnings


def main():
    if not sys.stdin.isatty() or sys.argv[1:] not in ([], ['--reset']):
        sys.exit('Run interactively without arguments (or --reset to replace an existing password).')
    warnings.simplefilter('error', getpass.GetPassWarning)
    os.umask(0o077)
    target = Path('/auth/verifier')
    lock = os.open(target.parent, os.O_RDONLY | os.O_DIRECTORY)
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    if target.exists() != ('--reset' in sys.argv):
        sys.exit('Already initialized. Use --reset.' if target.exists() else 'Run setup without --reset first.')
    password = getpass.getpass('New password (8–128 characters): ')
    if not password.strip() or not 8 <= len(password.encode('utf-16-le')) // 2 <= 128 or len(json.dumps({'password':password},ensure_ascii=False).encode())>512:
        sys.exit('Invalid password length or blank password.')
    if password != getpass.getpass('Confirm password: '):
        sys.exit('Passwords do not match.')
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac('sha256', password.encode(), salt, 600000)
    pending = target.with_name('.verifier-' + secrets.token_hex(10))
    with pending.open('x') as out:
        try:
            out.write(f'{salt.hex()}:{digest.hex()}')
            out.flush()
            os.fsync(out.fileno())
            pending.replace(target)
        finally:
            pending.unlink(missing_ok=True)
    print('Password saved. Start or restart the web service to apply it.')


if __name__ == '__main__':
    try:
        main()
    except (EOFError, KeyboardInterrupt, getpass.GetPassWarning):
        sys.exit('Password setup cancelled.')
