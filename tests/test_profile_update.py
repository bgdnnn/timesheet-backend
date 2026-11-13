import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch
from fastapi import HTTPException
from app.routers import me


def user():
    return SimpleNamespace(id=9,email='test@example.com',full_name=None,company='old',wage=20,role='user',
        is_calculator_enabled=True,employment_type='employed',guild_tax=None,has_payslip=False,
        is_auto_upload_enabled=True,auto_upload_provider='gmail',auto_upload_folder='INBOX',
        auto_upload_company=None,auto_upload_email='test@example.com',auto_upload_app_password='encrypted',pdf_password=None)


class ProfileUpdateTests(unittest.IsolatedAsyncioTestCase):
    def session(self, account):
        result=Mock(); result.scalars.return_value.first.return_value=account
        return SimpleNamespace(execute=AsyncMock(return_value=result),commit=AsyncMock(),rollback=AsyncMock())

    async def test_failed_verification_never_commits(self):
        account=user(); session=self.session(account)
        with patch.object(me,'run_in_threadpool',new=AsyncMock(side_effect=ValueError('bad login'))):
            with self.assertRaises(HTTPException) as result:
                await me.update_me(SimpleNamespace(state=SimpleNamespace()),me.MeUpdate(auto_upload_folder='missing'),user=account,session=session)
        self.assertEqual(result.exception.status_code,400)
        session.commit.assert_not_awaited()
        session.rollback.assert_awaited_once()

    async def test_post_commit_download_failure_returns_saved_profile_with_warning(self):
        account=user(); session=self.session(account)
        process=SimpleNamespace(wait=AsyncMock(),returncode=1)
        with patch.object(me,'run_in_threadpool',new=AsyncMock()), patch.object(me.asyncio,'create_subprocess_exec',new=AsyncMock(return_value=process)):
            result=await me.update_me(SimpleNamespace(state=SimpleNamespace()),me.MeUpdate(auto_upload_folder='INBOX'),user=account,session=session)
        session.commit.assert_awaited_once()
        self.assertIn('Settings saved',result.auto_upload_warning)

    async def test_ordinary_profile_change_does_not_access_mailbox(self):
        account=user(); session=self.session(account)
        with patch.object(me,'run_in_threadpool',new=AsyncMock()) as verify:
            result=await me.update_me(SimpleNamespace(state=SimpleNamespace()),me.MeUpdate(company='new'),user=account,session=session)
        verify.assert_not_awaited()
        self.assertEqual(result.company,'new')
