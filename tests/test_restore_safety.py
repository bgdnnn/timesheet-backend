import io
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from fastapi import HTTPException
from app.routers import admin_backups


class RestoreSafetyTests(unittest.TestCase):
    def test_archive_traversal_rejected_before_database_command(self):
        with tempfile.TemporaryDirectory() as tmp:
            archive=Path(tmp)/'unsafe.tar.gz'
            with tarfile.open(archive,'w:gz') as f:
                member=tarfile.TarInfo('../outside.sql'); member.size=4
                f.addfile(member,io.BytesIO(b'evil'))
            with patch.object(admin_backups,'get_safe_backup_path',return_value=archive), patch.object(admin_backups.subprocess,'run') as run:
                with self.assertRaises(HTTPException) as error:
                    admin_backups.restore_backup('unsafe.tar.gz',admin=object())
            self.assertEqual(error.exception.status_code,400)
            run.assert_not_called()
            self.assertFalse((Path(tmp)/'outside.sql').exists())
