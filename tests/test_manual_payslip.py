import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch
from app.routers import payslips
from app.schemas import ManualPayslipIn


class ManualPayslipTests(unittest.IsolatedAsyncioTestCase):
    async def test_historical_and_boundary_dates_select_correct_year(self):
        for date, year in [('12/10/2024','24-25'), ('05/04/2026','25-26'), ('06/04/2026','26-27')]:
            with self.subTest(date=date), tempfile.TemporaryDirectory() as tmp:
                existing = SimpleNamespace()
                result = Mock()
                result.scalars.return_value.first.return_value = existing
                session = SimpleNamespace(execute=AsyncMock(return_value=result), add=Mock(), commit=AsyncMock())
                with patch.object(payslips,'settings',SimpleNamespace(MEDIA_ROOT=tmp)), patch.object(payslips,'upsert_profile_from_payslip',new=AsyncMock()), patch.object(payslips,'recalculate_all_earnings',new=AsyncMock()):
                    await payslips.manual_payslip_entry(ManualPayslipIn(process_date=date,tax_period=12),user=SimpleNamespace(email='test@example.com'),session=session)
                query=session.execute.call_args.args[0].compile()
                self.assertIn(year, query.params.values())
                self.assertEqual(existing.process_date.strftime('%d/%m/%Y'), date)
