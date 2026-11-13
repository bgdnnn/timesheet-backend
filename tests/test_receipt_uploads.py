import asyncio
import io
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from starlette.datastructures import Headers, UploadFile
from app.routers import receipts
from app.utils.security import read_decrypted_file, is_file_encrypted


class ReceiptUploadTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.user = SimpleNamespace(id=7, email='receipt-test@example.com')

    async def upload(self, content):
        session = SimpleNamespace(add=Mock(), flush=AsyncMock(),
                                  commit=AsyncMock(), refresh=AsyncMock(), rollback=AsyncMock())
        upload = UploadFile(io.BytesIO(content), filename='receipt.png',
                            headers=Headers({'content-type': 'image/png'}))
        with patch.object(receipts, '_user_safe_path', return_value=self.root):
            return (await receipts.upload_receipts(
                entry_date='2026-10-22', time_entry_id=None, files=[upload],
                session=session, user=self.user))[0]

    async def test_deletion_and_concurrent_uploads_preserve_existing_files(self):
        first = await self.upload(b'first')
        second = await self.upload(b'second')
        third = await self.upload(b'third')
        self.assertTrue(is_file_encrypted(Path(first.file_path).read_bytes()))
        self.assertEqual(first.size_bytes, len(b'first'))
        Path(second.file_path).unlink()
        new = await asyncio.gather(*(self.upload(str(i).encode()) for i in range(20)))
        paths = [r.file_path for r in [first, third, *new]]
        self.assertEqual(len(paths), len(set(paths)))
        self.assertEqual(read_decrypted_file(first.file_path, self.user.email), b'first')
        self.assertEqual(read_decrypted_file(third.file_path, self.user.email), b'third')
        for i, row in enumerate(new):
            self.assertEqual(read_decrypted_file(row.file_path, self.user.email), str(i).encode())

    async def test_forced_collision_does_not_truncate_file(self):
        with patch.object(receipts.uuid, 'uuid4', return_value=SimpleNamespace(hex='fixed')):
            row = await self.upload(b'original')
            with self.assertRaises(FileExistsError):
                await self.upload(b'replacement')
        self.assertEqual(read_decrypted_file(row.file_path, self.user.email), b'original')
