import io
import unittest
from unittest.mock import patch
from fastapi import HTTPException
from starlette.datastructures import UploadFile
from app.utils import uploads


class UploadLimitsTests(unittest.IsolatedAsyncioTestCase):
    async def test_file_limit(self):
        with patch.object(uploads, 'MAX_FILE_BYTES', 3):
            self.assertEqual(await uploads.read_upload(UploadFile(io.BytesIO(b'abc'))), b'abc')
            with self.assertRaises(HTTPException) as result:
                await uploads.read_upload(UploadFile(io.BytesIO(b'abcd')))
            self.assertEqual(result.exception.status_code, 413)

    async def test_chunked_body_is_rejected_before_route(self):
        reached = []
        async def app(scope, receive, send): reached.append(True)
        chunks = iter([{'type':'http.request','body':b'abc','more_body':True}, {'type':'http.request','body':b'def','more_body':False}])
        async def receive(): return next(chunks)
        sent = []
        async def send(message): sent.append(message)
        with patch.object(uploads,'MAX_REQUEST_BYTES',5):
            await uploads.UploadLimitMiddleware(app)({'type':'http','method':'POST','headers':[]},receive,send)
        self.assertFalse(reached)
        self.assertEqual(sent[0]['status'],413)

    async def test_normal_body_replayed_exactly(self):
        received = []
        async def app(scope, receive, send):
            received.append(await receive())
        chunks = iter([{'type':'http.request','body':b'abc','more_body':True}, {'type':'http.request','body':b'def','more_body':False}])
        async def receive(): return next(chunks)
        async def send(message): pass
        await uploads.UploadLimitMiddleware(app)({'type':'http','method':'POST','headers':[]},receive,send)
        self.assertEqual(received,[{'type':'http.request','body':b'abcdef','more_body':False}])
