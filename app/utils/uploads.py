"""Bound uploads before multipart parsing and before loading individual files."""
import tempfile
import asyncio
from fastapi import HTTPException
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse

MAX_FILE_BYTES = 50 * 1024 * 1024
MAX_REQUEST_BYTES = 100 * 1024 * 1024


async def read_upload(upload):
    content = await upload.read(MAX_FILE_BYTES + 1)
    if len(content) > MAX_FILE_BYTES:
        raise HTTPException(413, f"Each file must be {MAX_FILE_BYTES // (1024 * 1024)} MiB or smaller")
    return content


class UploadLimitMiddleware:
    """Spool bounded bodies before invoking routes, including chunked requests."""
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http' or scope['method'] not in {'POST', 'PUT', 'PATCH'}:
            return await self.app(scope, receive, send)
        headers = dict(scope.get('headers', []))
        try:
            length = int(headers.get(b'content-length', b'0'))
        except ValueError:
            return await JSONResponse({'detail': 'Invalid Content-Length'}, 400)(scope, receive, send)
        if length < 0 or length > MAX_REQUEST_BYTES:
            return await JSONResponse({'detail': f"Request must be {MAX_REQUEST_BYTES // (1024 * 1024)} MiB or smaller"}, 413)(scope, receive, send)
        with tempfile.SpooledTemporaryFile(max_size=1024 * 1024) as body:
            total = 0
            async def collect():
                nonlocal total
                while True:
                    message = await receive()
                    if message['type'] == 'http.disconnect':
                        return False
                    chunk = message.get('body', b'')
                    total += len(chunk)
                    if total > MAX_REQUEST_BYTES:
                        return False
                    await run_in_threadpool(body.write, chunk)
                    if not message.get('more_body', False):
                        return True
            try:
                complete = await asyncio.wait_for(collect(), timeout=120)
            except asyncio.TimeoutError:
                return await JSONResponse({'detail': 'Request body timed out'}, 408)(scope, receive, send)
            if total > MAX_REQUEST_BYTES:
                return await JSONResponse({'detail': f"Request must be {MAX_REQUEST_BYTES // (1024 * 1024)} MiB or smaller"}, 413)(scope, receive, send)
            if not complete:
                return
            body.seek(0)
            replayed = False
            async def replay():
                nonlocal replayed
                if replayed:
                    return await receive()
                chunk = await run_in_threadpool(body.read, 64 * 1024)
                more = body.tell() < total
                replayed = not more
                return {'type': 'http.request', 'body': chunk, 'more_body': more}
            await self.app(scope, replay, send)
