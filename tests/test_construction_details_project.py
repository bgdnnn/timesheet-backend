import io
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from starlette.datastructures import Headers, UploadFile
from app.routers import construction_details
from app.schemas import ConstructionDetailUpdate
from app.models import ConstructionDetail, Project, User


class ConstructionDetailProjectTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.user = SimpleNamespace(id=1, email="testuser@example.com")

    async def test_upload_with_project(self):
        dummy_project = Project(id=42, name="Crossrail Station", client="TfL")

        mock_session = AsyncMock()
        mock_result = Mock()
        mock_result.scalars.return_value.first.return_value = dummy_project
        mock_session.execute.return_value = mock_result
        mock_session.add = Mock()
        mock_session.commit = AsyncMock()
        mock_session.refresh = AsyncMock()

        upload = UploadFile(
            io.BytesIO(b"%PDF-1.4 dummy content"),
            filename="detail_drawing.pdf",
            headers=Headers({"content-type": "application/pdf"}),
        )

        with patch("app.routers.construction_details.settings.MEDIA_ROOT", str(self.root)):
            res = await construction_details.upload_construction_detail(
                file=upload,
                name="Ceiling Fire Barrier",
                manufacturer="Promat",
                details="Class 0 fire protection specification",
                project_id=42,
                user=self.user,
                session=mock_session,
            )

            self.assertEqual(res.name, "Ceiling Fire Barrier")
            self.assertEqual(res.manufacturer, "Promat")
            self.assertEqual(res.project_id, 42)
            self.assertEqual(res.project_name, "Crossrail Station")

    async def test_update_project_assignment(self):
        detail = ConstructionDetail(
            id=10,
            created_by=self.user.email,
            name="Acoustic Wall Detail",
            manufacturer="Knauf",
            project_id=None,
            project_name=None,
            file_path=str(self.root / "file.pdf"),
            filename="file.pdf",
        )

        dummy_project = Project(id=99, name="Terminal 5", client="BA")

        mock_session = AsyncMock()
        # First execute gets detail, second gets project
        mock_detail_res = Mock()
        mock_detail_res.scalars.return_value.first.return_value = detail

        mock_proj_res = Mock()
        mock_proj_res.scalars.return_value.first.return_value = dummy_project

        mock_session.execute.side_effect = [mock_detail_res, mock_proj_res]
        mock_session.commit = AsyncMock()
        mock_session.refresh = AsyncMock()

        update_payload = ConstructionDetailUpdate(project_id=99)
        updated = await construction_details.update_construction_detail(
            detail_id=10,
            payload=update_payload,
            user=self.user,
            session=mock_session,
        )

        self.assertEqual(updated.project_id, 99)
        self.assertEqual(updated.project_name, "Terminal 5")

    async def test_upload_with_folder_path(self):
        mock_session = AsyncMock()
        mock_session.add = Mock()
        mock_session.commit = AsyncMock()
        mock_session.refresh = AsyncMock()

        upload = UploadFile(
            io.BytesIO(b"%PDF-1.4 dummy content"),
            filename="parapet_detail.pdf",
            headers=Headers({"content-type": "application/pdf"}),
        )

        with patch("app.routers.construction_details.settings.MEDIA_ROOT", str(self.root)):
            res = await construction_details.upload_construction_detail(
                file=upload,
                name="Parapet Flashings",
                manufacturer="Kingspan",
                folder_path="Roofing/Parapets",
                user=self.user,
                session=mock_session,
            )

            self.assertEqual(res.name, "Parapet Flashings")
            self.assertEqual(res.folder_path, "Roofing/Parapets")

    async def test_batch_upload_preserves_folder_hierarchy(self):
        mock_session = AsyncMock()
        mock_session.add = Mock()
        mock_session.commit = AsyncMock()
        mock_session.refresh = AsyncMock()

        file1 = UploadFile(
            io.BytesIO(b"file 1 content"),
            filename="ridge.pdf",
            headers=Headers({"content-type": "application/pdf"}),
        )
        file2 = UploadFile(
            io.BytesIO(b"file 2 content"),
            filename="eaves.pdf",
            headers=Headers({"content-type": "application/pdf"}),
        )

        folder_json = '{"ridge.pdf": "Kingspan/Roofs/Ridges", "eaves.pdf": "Kingspan/Roofs/Eaves"}'

        with patch("app.routers.construction_details.settings.MEDIA_ROOT", str(self.root)):
            res = await construction_details.batch_upload_construction_details(
                files=[file1, file2],
                folder_paths_json=folder_json,
                user=self.user,
                session=mock_session,
            )

            self.assertEqual(len(res), 2)
            self.assertEqual(res[0].folder_path, "Kingspan/Roofs/Ridges")
            self.assertEqual(res[0].manufacturer, "Kingspan")
            self.assertEqual(res[1].folder_path, "Kingspan/Roofs/Eaves")

    async def test_project_shares_get_and_update(self):
        admin = SimpleNamespace(id=1, email="admin@example.com", role="admin")
        dummy_project = Project(id=5, name="Hospital Wing", client="NHS")
        users = [
            User(id=1, email="admin@example.com", full_name="Admin User", role="admin"),
            User(id=2, email="worker@example.com", full_name="Site Worker", role="user"),
        ]

        mock_session = AsyncMock()
        mock_proj_res = Mock()
        mock_proj_res.scalars.return_value.first.return_value = dummy_project

        mock_users_res = Mock()
        mock_users_res.scalars.return_value.all.return_value = users

        mock_shares_res = Mock()
        mock_shares_res.scalars.return_value.all.return_value = [2]

        mock_session.execute.side_effect = [mock_proj_res, mock_users_res, mock_shares_res]

        shares = await construction_details.get_project_shares(
            project_id=5,
            admin=admin,
            session=mock_session,
        )

        self.assertEqual(len(shares), 2)
        worker_share = next(s for s in shares if s.user_id == 2)
        self.assertTrue(worker_share.is_shared)
        admin_share = next(s for s in shares if s.user_id == 1)
        self.assertFalse(admin_share.is_shared)



if __name__ == "__main__":
    unittest.main()
