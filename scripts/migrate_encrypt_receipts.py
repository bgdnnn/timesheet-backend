"""Encrypt legacy receipt files with a verified backup; no database writes.

Run with --apply to migrate. Stop the API during migration to prevent file races.
"""
import argparse
import hashlib
import json
import os
import sys
import tarfile
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from app.config import settings
from app.utils.security import encrypt_file_bytes, decrypt_file_bytes, is_file_encrypted, write_encrypted_file


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    engine = create_engine(make_url(settings.DATABASE_URL).set(drivername='postgresql+psycopg2'))
    with engine.connect() as connection:
        rows = connection.execute(text('SELECT file_path, created_by FROM receipts')).all()
    engine.dispose()
    root = Path(settings.MEDIA_ROOT).resolve()
    owners = {}
    pending = []
    for filename, email in rows:
        path = Path(filename).resolve()
        if not path.is_relative_to(root):
            raise RuntimeError('Receipt path is outside MEDIA_ROOT')
        if path in owners and owners[path] != email:
            raise RuntimeError('Receipt file has conflicting owners')
        if path in owners:
            continue
        owners[path] = email
        raw = path.read_bytes()  # Missing files abort before making any changes.
        if not is_file_encrypted(raw):
            encrypted = encrypt_file_bytes(raw, email)
            assert decrypt_file_bytes(encrypted, email) == raw
            pending.append((path, email, hashlib.sha256(raw).hexdigest()))
    print(f'Receipts: {len(rows)} rows; {len(owners)} files; {len(pending)} require encryption')
    if not args.apply or not pending:
        return
    stamp = datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')
    backup = Path('/srv/backups/timesheet') / f'receipts_before_encryption_{stamp}'
    backup.mkdir(mode=0o700)
    archive_path = backup / 'receipts.tar.gz'
    with archive_path.open('xb') as archive_file:
        os.chmod(archive_path, 0o600)
        with tarfile.open(fileobj=archive_file, mode='w:gz') as archive:
            for path, _, _ in pending:
                archive.add(path, arcname=str(path.relative_to(root)), recursive=False)
    # Verify every plaintext backup before modifying the original files.
    with tarfile.open(archive_path, 'r:gz') as archive:
        for path, _, digest in pending:
            member = archive.extractfile(str(path.relative_to(root)))
            assert member is not None and hashlib.sha256(member.read()).hexdigest() == digest
    manifest = {str(path.relative_to(root)): digest for path, _, digest in pending}
    (backup / 'sha256.json').write_text(json.dumps(manifest, indent=2))
    for path, email, digest in pending:
        raw = path.read_bytes()
        assert hashlib.sha256(raw).hexdigest() == digest
        write_encrypted_file(path, raw, email)
        assert hashlib.sha256(decrypt_file_bytes(path.read_bytes(), email)).hexdigest() == digest
    print(f'Encrypted and verified {len(pending)} files; backup: {backup}')


if __name__ == '__main__':
    main()
