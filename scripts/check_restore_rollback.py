"""Integration rehearsal: uses sudo postgres to create/drop a uniquely named scratch DB.
Never connects to the Timesheet production database.
"""
import sys
sys.path.insert(0, str(__import__('pathlib').Path(__file__).resolve().parents[1]))
import gzip, os, subprocess, tempfile, uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from fastapi import HTTPException
from app.routers import admin_backups as mod
name = 'ts_restore_regression_' + uuid.uuid4().hex[:12]
run = subprocess.run
base = ['sudo', '-n', '-u', 'postgres']
def psql(sql):
    return run(base + ['psql','-X','-At','-d',name,'-c',sql],check=True,capture_output=True,text=True).stdout.strip()
run(base + ['createdb',name],check=True)
try:
    psql('CREATE TABLE sentinel(value text); INSERT INTO sentinel VALUES (\'keep me\');')
    with tempfile.TemporaryDirectory() as tmp:
        # postgres needs to read the extracted SQL in the mocked subprocess.
        def execute(cmd, **kwargs):
            if cmd[0] == 'psql':
                sqlfile=Path(cmd[cmd.index('-f')+1]); sqlfile.parent.chmod(0o755); sqlfile.chmod(0o644)
                cmd=base+cmd
            return run(cmd,**kwargs)
        archive=Path(tmp)/'invalid.sql.gz'
        with gzip.open(archive,'wt') as f: f.write('CREATE TABLE restored(id integer);\nSELECT deliberate_missing_function();\n')
        config=SimpleNamespace(DATABASE_URL=f'postgresql://postgres@localhost/{name}', MEDIA_ROOT=str(Path(tmp)/'media'))
        # Use peer auth over the Unix socket, without production credentials.
        config.DATABASE_URL=f'postgresql://postgres@/{name}'
        from sqlalchemy.engine import make_url
        dbconfig=make_url(config.DATABASE_URL)
        dbconfig=SimpleNamespace(password='',host='/var/run/postgresql',port=5432,username='postgres',database=name)
        with patch.object(mod,'get_safe_backup_path',return_value=archive), patch.object(mod,'make_url',return_value=dbconfig), patch.object(mod,'settings',config), patch.object(mod.subprocess,'run',side_effect=execute):
            try: mod.restore_backup('invalid.sql.gz',admin=object())
            except HTTPException as e: assert e.status_code==500
            else: raise AssertionError('restore falsely reported success')
        assert psql('SELECT value FROM sentinel')=='keep me'
        assert psql("SELECT to_regclass('public.restored') IS NULL")=='t'
        print('PASS: failed restore returned an error and preserved all original scratch data')
        # Exercise a normal pg_dump restore through the same endpoint as well.
        dump = run(base + ['pg_dump', name], check=True, capture_output=True).stdout
        archive = Path(tmp) / 'valid.sql.gz'
        with gzip.open(archive, 'wb') as f:
            f.write(dump)
        psql("UPDATE sentinel SET value='changed after backup'")
        with patch.object(mod,'get_safe_backup_path',return_value=archive), patch.object(mod,'make_url',return_value=dbconfig), patch.object(mod,'settings',config), patch.object(mod.subprocess,'run',side_effect=execute):
            result = mod.restore_backup('valid.sql.gz', admin=object())
        assert result['status'] == 'success'
        assert psql('SELECT value FROM sentinel') == 'keep me'
        print('PASS: valid pg_dump backup restored successfully on the scratch database')

finally:
    run(base+['dropdb',name],check=True)
