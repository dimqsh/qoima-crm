import shutil
import tempfile
from datetime import datetime, timezone as dt_timezone
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from core.enums import UserRole
from src.attendance.models import AttendanceRecord
from src.employees.models import Employee

JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 64
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


def utc(year, month, day, hour, minute=0):
    return datetime(year, month, day, hour, minute, tzinfo=dt_timezone.utc)


def at(moment):
    """Freeze "now". Asia/Almaty is UTC+5, so utc(..., 4, 50) is 09:50 local."""
    return mock.patch("django.utils.timezone.now", return_value=moment)


class AttendanceTestBase(TestCase):
    def setUp(self):
        self.private_root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.private_root, ignore_errors=True)
        overrides = override_settings(
            PRIVATE_MEDIA_ROOT=Path(self.private_root),
            ATTENDANCE_TIME_ZONE="Asia/Almaty",
            ATTENDANCE_LATE_AFTER="10:30",
        )
        overrides.enable()
        self.addCleanup(overrides.disable)

        User = get_user_model()
        self.client = APIClient()
        self.alice = User.objects.create_user(
            username="alice", email="alice@example.com", password="pw",
            first_name="Алия", last_name="Ахметова", role=UserRole.EMPLOYEE,
        )
        Employee.objects.create(user=self.alice, role="Developer", salary="1.00")
        self.bob = User.objects.create_user(
            username="bob", email="bob@example.com", password="pw",
            role=UserRole.EMPLOYEE,
        )
        Employee.objects.create(user=self.bob, role="Designer", salary="1.00")
        self.manager = User.objects.create_user(
            username="boss", email="boss@example.com", password="pw",
            role=UserRole.EMPLOYEE,
        )
        Employee.objects.create(
            user=self.manager, role="Lead", salary="1.00", attendance_can_manage=True
        )
        self.collaborator = User.objects.create_user(
            username="client", email="client@example.com", password="pw",
            role=UserRole.COLLABORATOR,
        )

    def check_in(self, user, moment, remote=False, photo=JPEG, screenshot=PNG):
        self.client.force_authenticate(user)
        with at(moment):
            return self.client.post(
                "/api/attendance/check-in/",
                {
                    "photo": SimpleUploadedFile("p.jpg", photo, "image/jpeg"),
                    "screenshot": SimpleUploadedFile("s.png", screenshot, "image/png"),
                    "remote": "true" if remote else "false",
                },
                format="multipart",
            )

    def check_out(self, user, moment, summary="Сделал задачи"):
        self.client.force_authenticate(user)
        with at(moment):
            return self.client.post(
                "/api/attendance/check-out/", {"work_summary": summary}, format="json"
            )


class CheckInTests(AttendanceTestBase):
    def test_on_time_check_in_stores_private_captures(self):
        response = self.check_in(self.alice, utc(2026, 12, 18, 4, 50))  # 09:50

        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["status"], "present")
        self.assertEqual(response.data["date"], "2026-12-18")
        self.assertTrue(response.data["has_photo"])
        self.assertTrue(response.data["has_screenshot"])

        record = AttendanceRecord.objects.get()
        photo_path = Path(record.check_in_photo.path)
        self.assertTrue(photo_path.is_relative_to(Path(self.private_root)))
        self.assertFalse(photo_path.is_relative_to(Path(settings.MEDIA_ROOT)))

        photo = self.client.get(f"/api/attendance/{record.id}/photo/")
        self.assertEqual(photo.status_code, 200)
        self.assertEqual(photo["Content-Type"], "image/jpeg")
        self.assertEqual(b"".join(photo.streaming_content), JPEG)

        screenshot = self.client.get(f"/api/attendance/{record.id}/screenshot/")
        self.assertEqual(screenshot["Content-Type"], "image/png")

    def test_check_in_at_late_threshold_is_on_time_and_after_is_late(self):
        on_edge = self.check_in(self.alice, utc(2026, 12, 18, 5, 30, ))  # 10:30
        late = self.check_in(self.bob, utc(2026, 12, 18, 5, 31))  # 10:31

        self.assertEqual(on_edge.data["status"], "present")
        self.assertEqual(late.data["status"], "late")

    def test_remote_check_in_is_never_late(self):
        response = self.check_in(self.alice, utc(2026, 12, 18, 7), remote=True)  # 12:00

        self.assertEqual(response.data["status"], "remote")

    def test_local_date_is_used_not_utc_date(self):
        # 2026-12-17 20:00 UTC is already 2026-12-18 01:00 in Almaty.
        response = self.check_in(self.alice, utc(2026, 12, 17, 20))

        self.assertEqual(response.data["date"], "2026-12-18")

    def test_second_check_in_same_day_is_rejected(self):
        self.check_in(self.alice, utc(2026, 12, 18, 4))
        again = self.check_in(self.alice, utc(2026, 12, 18, 6))

        self.assertEqual(again.status_code, 400)
        self.assertEqual(AttendanceRecord.objects.count(), 1)

    def test_non_image_capture_is_rejected(self):
        response = self.check_in(
            self.alice, utc(2026, 12, 18, 4), photo=b"<html>not an image</html>"
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("photo", response.data)
        self.assertFalse(AttendanceRecord.objects.exists())

    def test_captures_are_required(self):
        self.client.force_authenticate(self.alice)
        response = self.client.post("/api/attendance/check-in/", {}, format="multipart")

        self.assertEqual(response.status_code, 400)
        self.assertIn("photo", response.data)
        self.assertIn("screenshot", response.data)

    def test_collaborator_cannot_use_attendance(self):
        response = self.check_in(self.collaborator, utc(2026, 12, 18, 4))

        self.assertEqual(response.status_code, 403)


class CheckOutTests(AttendanceTestBase):
    def test_check_out_records_summary_and_hours(self):
        self.check_in(self.alice, utc(2026, 12, 18, 5))  # 10:00
        response = self.check_out(self.alice, utc(2026, 12, 18, 13, 30))  # 18:30

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["work_summary"], "Сделал задачи")
        self.assertEqual(response.data["worked_hours"], 8.5)
        self.assertFalse(response.data["is_open"])

    def test_check_out_after_midnight_closes_yesterdays_shift(self):
        self.check_in(self.alice, utc(2026, 12, 17, 5))  # 17th 10:00
        response = self.check_out(self.alice, utc(2026, 12, 17, 19, 30))  # 18th 00:30

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["date"], "2026-12-17")
        self.assertEqual(response.data["worked_hours"], 14.5)

    def test_check_out_requires_summary(self):
        self.check_in(self.alice, utc(2026, 12, 18, 5))
        response = self.check_out(self.alice, utc(2026, 12, 18, 13), summary="   ")

        self.assertEqual(response.status_code, 400)

    def test_check_out_without_check_in_is_rejected(self):
        response = self.check_out(self.alice, utc(2026, 12, 18, 13))

        self.assertEqual(response.status_code, 400)

    def test_today_reports_forgotten_check_out_from_yesterday(self):
        self.check_in(self.alice, utc(2026, 12, 17, 5))
        self.client.force_authenticate(self.alice)
        with at(utc(2026, 12, 18, 4)):
            response = self.client.get("/api/attendance/today/")

        self.assertEqual(response.data["date"], "2026-12-18")
        self.assertIsNone(response.data["record"])
        self.assertEqual(response.data["pending_check_out"]["date"], "2026-12-17")
        self.assertFalse(response.data["can_manage"])
        self.assertEqual(response.data["late_after"], "10:30")


class AbsenceTests(AttendanceTestBase):
    def test_employee_reports_sick_day(self):
        self.client.force_authenticate(self.alice)
        with at(utc(2026, 12, 18, 3)):
            response = self.client.post(
                "/api/attendance/absence/",
                {"status": "sick", "comment": "Температура"},
                format="json",
            )

        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["status"], "sick")
        self.assertEqual(response.data["date"], "2026-12-18")

    def test_employee_cannot_backdate_absence_or_use_working_status(self):
        self.client.force_authenticate(self.alice)
        with at(utc(2026, 12, 18, 3)):
            past = self.client.post(
                "/api/attendance/absence/",
                {"status": "vacation", "date": "2026-12-10", "comment": "Отпуск"},
                format="json",
            )
            working = self.client.post(
                "/api/attendance/absence/",
                {"status": "present", "comment": "Был"},
                format="json",
            )

        self.assertEqual(past.status_code, 400)
        self.assertEqual(working.status_code, 400)


class VisibilityAndReviewTests(AttendanceTestBase):
    def setUp(self):
        super().setUp()
        self.check_in(self.alice, utc(2026, 12, 18, 4))  # present
        self.check_in(self.bob, utc(2026, 12, 18, 6))  # late
        self.alice_record = AttendanceRecord.objects.get(user=self.alice)
        self.bob_record = AttendanceRecord.objects.get(user=self.bob)

    def test_every_employee_sees_whole_team_with_captures(self):
        self.client.force_authenticate(self.alice)

        listed = self.client.get("/api/attendance/")
        others_photo = self.client.get(f"/api/attendance/{self.bob_record.id}/photo/")
        summary = self.client.get("/api/attendance/summary/")

        self.assertEqual(listed.data["count"], 2)
        self.assertEqual(others_photo.status_code, 200)
        self.assertEqual(summary.data["totals"]["total"], 2)

    def test_employee_cannot_change_someone_elses_record(self):
        self.client.force_authenticate(self.alice)

        response = self.client.patch(
            f"/api/attendance/{self.bob_record.id}/",
            {"work_summary": "Чужой отчёт"},
            format="json",
        )

        self.assertEqual(response.status_code, 403)
        self.bob_record.refresh_from_db()
        self.assertEqual(self.bob_record.work_summary, "")

    def test_collaborator_cannot_see_team_records(self):
        self.client.force_authenticate(self.collaborator)

        self.assertEqual(self.client.get("/api/attendance/").status_code, 403)
        photo = self.client.get(f"/api/attendance/{self.bob_record.id}/photo/")
        self.assertEqual(photo.status_code, 403)

    def test_today_lists_whole_team_including_not_checked_in(self):
        self.client.force_authenticate(self.alice)
        with at(utc(2026, 12, 18, 8)):
            response = self.client.get("/api/attendance/today/")

        team = {row["user_name"]: row for row in response.data["team"]}
        self.assertEqual(set(team), {"Алия Ахметова", "bob", "boss"})
        self.assertEqual(team["bob"]["record"]["status"], "late")
        self.assertEqual(team["bob"]["position"], "Designer")
        self.assertIsNone(team["boss"]["record"])

    def test_manager_sees_everyone_and_filters(self):
        self.client.force_authenticate(self.manager)

        listed = self.client.get("/api/attendance/")
        late_only = self.client.get("/api/attendance/", {"status": "late"})
        bobs_photo = self.client.get(f"/api/attendance/{self.bob_record.id}/photo/")

        self.assertEqual(listed.data["count"], 2)
        self.assertEqual([r["user"] for r in late_only.data["results"]], [self.bob.id])
        self.assertEqual(bobs_photo.status_code, 200)

    def test_only_manager_can_confirm(self):
        self.client.force_authenticate(self.alice)
        denied = self.client.post(f"/api/attendance/{self.alice_record.id}/confirm/")

        self.client.force_authenticate(self.manager)
        confirmed = self.client.post(f"/api/attendance/{self.alice_record.id}/confirm/")
        undone = self.client.post(
            f"/api/attendance/{self.alice_record.id}/confirm/",
            {"confirmed": False},
            format="json",
        )

        self.assertEqual(denied.status_code, 403)
        self.assertTrue(confirmed.data["confirmed"])
        self.assertEqual(confirmed.data["confirmed_by_name"], "boss")
        self.assertFalse(undone.data["confirmed"])

    def test_employee_edits_only_text_of_unconfirmed_own_record(self):
        self.client.force_authenticate(self.bob)
        response = self.client.patch(
            f"/api/attendance/{self.bob_record.id}/",
            {"status": "present", "work_summary": "Дизайн"},
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["status"], "late")
        self.assertEqual(response.data["work_summary"], "Дизайн")

        self.bob_record.confirmed_at = self.bob_record.check_in_at
        self.bob_record.save()
        locked = self.client.patch(
            f"/api/attendance/{self.bob_record.id}/",
            {"work_summary": "Другое"},
            format="json",
        )
        self.assertEqual(locked.status_code, 403)

    def test_manager_corrects_status_and_times(self):
        self.client.force_authenticate(self.manager)
        response = self.client.patch(
            f"/api/attendance/{self.bob_record.id}/",
            {"status": "present", "check_out_at": "2026-12-18T14:00:00Z"},
            format="json",
        )
        bad = self.client.patch(
            f"/api/attendance/{self.bob_record.id}/",
            {"check_out_at": "2026-12-18T01:00:00Z"},
            format="json",
        )

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["status"], "present")
        self.assertEqual(response.data["worked_hours"], 8.0)
        self.assertEqual(bad.status_code, 400)

    def test_only_manager_can_delete_and_files_are_removed(self):
        photo_path = Path(self.alice_record.check_in_photo.path)

        self.client.force_authenticate(self.alice)
        denied = self.client.delete(f"/api/attendance/{self.alice_record.id}/")
        self.client.force_authenticate(self.manager)
        deleted = self.client.delete(f"/api/attendance/{self.alice_record.id}/")

        self.assertEqual(denied.status_code, 403)
        self.assertEqual(deleted.status_code, 204)
        self.assertFalse(photo_path.exists())

    def test_summary_counts_by_status_and_user(self):
        self.check_out(self.alice, utc(2026, 12, 18, 12))  # 09:00 -> 17:00 local
        self.client.force_authenticate(self.manager)

        response = self.client.get(
            "/api/attendance/summary/",
            {"from_date": "2026-12-18", "to_date": "2026-12-18"},
        )

        totals = response.data["totals"]
        self.assertEqual(totals["total"], 2)
        self.assertEqual(totals["present"], 1)
        self.assertEqual(totals["late"], 1)
        self.assertEqual(totals["hours"], 8.0)
        self.assertEqual(
            [row["user_name"] for row in response.data["by_user"]],
            ["bob", "Алия Ахметова"],
        )
