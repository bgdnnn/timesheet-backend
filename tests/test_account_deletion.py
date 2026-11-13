import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from fastapi import HTTPException
from app.routers.admin import delete_user


class AccountDeletionTests(unittest.IsolatedAsyncioTestCase):
    async def test_accounts_with_records_are_preserved(self):
        target=SimpleNamespace(id=9,email='test@example.com')
        identity=Mock(); identity.scalar_one_or_none.return_value=target
        records=Mock(); records.first.return_value=(1,)
        session=SimpleNamespace(execute=AsyncMock(side_effect=[identity,records]),delete=AsyncMock(),commit=AsyncMock())
        with self.assertRaises(HTTPException) as result:
            await delete_user(9,session=session,admin=SimpleNamespace(id=1))
        self.assertEqual(result.exception.status_code,409)
        session.delete.assert_not_awaited()
        session.commit.assert_not_awaited()
