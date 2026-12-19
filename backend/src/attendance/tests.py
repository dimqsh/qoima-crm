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

    def check_out(self, user, moment, summary="Сделал задачи", captures=True):
        self.client.force_authenticate(user)
        data = {"work_summary": summary}
        if captures:
            data["photo"] = SimpleUploadedFile("p.jpg", JPEG, "image/jpeg")
            data["screenshot"] = SimpleUploadedFile("s.png", PNG, "image/png")
        with at(moment):
            return self.client.post("/api/attendance/check-out/", data, format="multipart")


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


def build_sheet_xlsx(rows, images=()):
    """A minimal .xlsx shaped like the team's old "Учет посещаемости" sheet.

    rows: list of lists of cell values (str or float) starting at row 10;
    images: [(row, col, bytes)] anchored at the top-left of that cell.
    """
    import io
    import zipfile
    from xml.sax.saxutils import escape

    header = [
        "Дата", "ФИО сотрудника", "Статус", "Время прихода", "Время ухода",
        "Отработано часов", "Фото с компа (приход / время на экране)",
        "Фото с рабочего места (уход / присутствие)", "Подтверждение",
        "Причина отсутствия / Комментарий", "Что было сделано за день",
    ]

    def cell(r, c, value):
        ref = f"{chr(64 + c)}{r}"
        if isinstance(value, (int, float)):
            return f'<c r="{ref}"><v>{value}</v></c>'
        return f'<c r="{ref}" t="inlineStr"><is><t>{escape(value)}</t></is></c>'

    sheet_rows = [
        f'<row r="9">{"".join(cell(9, i + 2, h) for i, h in enumerate(header))}</row>'
    ]
    for offset, values in enumerate(rows):
        r = 10 + offset
        cells = "".join(cell(r, i + 2, v) for i, v in enumerate(values) if v not in (None, ""))
        sheet_rows.append(f'<row r="{r}" ht="100" customHeight="1">{cells}</row>')

    main = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    rel_ns = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    pkg = "http://schemas.openxmlformats.org/package/2006/relationships"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(
            "xl/workbook.xml",
            f'<workbook xmlns="{main}" xmlns:r="{rel_ns}"><sheets>'
            f'<sheet name="Учет посещаемости" sheetId="1" r:id="rId1"/></sheets></workbook>',
        )
        z.writestr(
            "xl/_rels/workbook.xml.rels",
            f'<Relationships xmlns="{pkg}"><Relationship Id="rId1" Type="ws" '
            f'Target="worksheets/sheet1.xml"/></Relationships>',
        )
        z.writestr(
            "xl/worksheets/sheet1.xml",
            f'<worksheet xmlns="{main}"><sheetFormatPr defaultRowHeight="15.75" '
            f'defaultColWidth="12.63"/><sheetData>{"".join(sheet_rows)}</sheetData></worksheet>',
        )
        if images:
            z.writestr(
                "xl/worksheets/_rels/sheet1.xml.rels",
                f'<Relationships xmlns="{pkg}"><Relationship Id="rId1" Type="drawing" '
                f'Target="../drawings/drawing1.xml"/></Relationships>',
            )
            anchors, rels = [], []
            for i, (r, c, data) in enumerate(images, start=1):
                z.writestr(f"xl/media/image{i}.jpg", data)
                rels.append(
                    f'<Relationship Id="rId{i}" Type="image" Target="../media/image{i}.jpg"/>'
                )
                anchors.append(
                    f"<xdr:oneCellAnchor><xdr:from><xdr:col>{c - 1}</xdr:col><xdr:colOff>0</xdr:colOff>"
                    f"<xdr:row>{r - 1}</xdr:row><xdr:rowOff>0</xdr:rowOff></xdr:from>"
                    f'<xdr:ext cx="600000" cy="600000"/><xdr:pic><xdr:blipFill>'
                    f'<a:blip r:embed="rId{i}"/></xdr:blipFill></xdr:pic></xdr:oneCellAnchor>'
                )
            z.writestr(
                "xl/drawings/drawing1.xml",
                '<xdr:wsDr xmlns:xdr="http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing" '
                'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
                f'xmlns:r="{rel_ns}">{"".join(anchors)}</xdr:wsDr>',
            )
            z.writestr(
                "xl/drawings/_rels/drawing1.xml.rels",
                f'<Relationships xmlns="{pkg}">{"".join(rels)}</Relationships>',
            )
    return buf.getvalue()


# Excel serial for 2026-12-15
DEC_15 = 46371


class SheetImportTests(AttendanceTestBase):
    def sheet(self):
        return build_sheet_xlsx(
            [
                # date, name, status, in, out, hours, photo, photo out, confirmed, comment, summary
                [DEC_15, "Алия Ахметова", "Опоздал", 0.4583333333, 0.75, "", "", "",
                 "Подтверждено", "", "Сделала отчёт"],
                [DEC_15, "bob", "Присутствует", "10:30:00", "00:00:00", "", "", "", "", "", ""],
                [DEC_15 + 1, "Алия", "Больничный", "", "", "", "", "", "", "Температура", ""],
                [DEC_15 + 1, "Неизвестный", "Присутствует", "7.00", "", "", "", "", "", "", ""],
                [DEC_15 + 1, "bob", "", "", "", "", "Работал из дома", "", "", "", ""],
            ],
            images=[(10, 8, JPEG)],
        )

    def post(self, user, commit=False, mapping=None):
        import json

        self.client.force_authenticate(user)
        data = {
            "file": SimpleUploadedFile("sheet.xlsx", self.sheet()),
            "commit": "true" if commit else "false",
        }
        if mapping is not None:
            data["mapping"] = json.dumps(mapping)
        return self.client.post("/api/attendance/import-sheet/", data, format="multipart")

    def test_preview_matches_people_and_changes_nothing(self):
        response = self.post(self.manager)

        self.assertEqual(response.status_code, 200)
        people = {p["name"]: p["user"] for p in response.data["people"]}
        self.assertEqual(people["Алия Ахметова"], self.alice.id)
        self.assertEqual(people["Алия"], self.alice.id)
        self.assertEqual(people["bob"], self.bob.id)
        self.assertIsNone(people["Неизвестный"])
        actions = [r["action"] for r in response.data["rows"]]
        self.assertEqual(actions, ["create", "create", "create", "skip_no_user", "skip_empty"])
        first = response.data["rows"][0]
        self.assertEqual((first["check_in"], first["check_out"]), ("11:00", "18:00"))
        self.assertTrue(first["has_photo"])
        self.assertEqual(AttendanceRecord.objects.count(), 0)

    def test_commit_creates_records_once(self):
        response = self.post(self.manager, commit=True)

        self.assertEqual(response.data["created"], 3)
        alice_day = AttendanceRecord.objects.get(user=self.alice, date="2026-12-15")
        self.assertEqual(alice_day.status, "late")
        self.assertEqual(alice_day.check_in_at, utc(2026, 12, 15, 6))
        self.assertEqual(alice_day.check_out_at, utc(2026, 12, 15, 13))
        self.assertEqual(alice_day.work_summary, "Сделала отчёт")
        self.assertEqual(alice_day.confirmed_by, self.manager)
        self.assertTrue(alice_day.check_in_photo)
        self.assertEqual(
            self.client.get(f"/api/attendance/{alice_day.id}/photo/").status_code, 200
        )
        bob_day = AttendanceRecord.objects.get(user=self.bob, date="2026-12-15")
        # left at 00:00 -> the next calendar day, not before arrival
        self.assertEqual(bob_day.check_out_at, utc(2026, 12, 15, 19))
        self.assertIsNone(bob_day.confirmed_at)
        sick = AttendanceRecord.objects.get(user=self.alice, date="2026-12-16")
        self.assertEqual((sick.status, sick.comment, sick.check_in_at), ("sick", "Температура", None))

        again = self.post(self.manager, commit=True)
        self.assertEqual(again.data["created"], 0)
        self.assertEqual(AttendanceRecord.objects.count(), 3)

    def test_manual_mapping_overrides_the_guess(self):
        response = self.post(
            self.manager, commit=True, mapping={"Неизвестный": self.bob.id, "Алия": None}
        )

        self.assertEqual(response.data["created"], 3)
        unknown = AttendanceRecord.objects.get(user=self.bob, date="2026-12-16")
        self.assertEqual(unknown.check_in_at, utc(2026, 12, 16, 2))
        self.assertFalse(AttendanceRecord.objects.filter(user=self.alice, date="2026-12-16").exists())

    def test_only_managers_can_import(self):
        self.assertEqual(self.post(self.alice).status_code, 403)

    def test_rejects_a_file_that_is_not_xlsx(self):
        self.client.force_authenticate(self.manager)
        response = self.client.post(
            "/api/attendance/import-sheet/",
            {"file": SimpleUploadedFile("x.xlsx", b"not a zip")},
            format="multipart",
        )
        self.assertEqual(response.status_code, 400)


@override_settings(
    TELEGRAM_BOT_TOKEN="123:test",
    TELEGRAM_WEBHOOK_SECRET="",
    ATTENDANCE_TELEGRAM_ASYNC=False,
)
class TelegramPhotoStorageTests(AttendanceTestBase):
    def setUp(self):
        super().setUp()
        from django.core.cache import cache

        cache.clear()
        self.calls = []
        self.telegram_down = False
        patcher = mock.patch("src.attendance.telegram_storage.call", side_effect=self.fake_call)
        patcher.start()
        self.addCleanup(patcher.stop)
        downloader = mock.patch(
            "src.attendance.telegram_storage.download", return_value=b"\xff\xd8\xfftelegram"
        )
        self.download = downloader.start()
        self.addCleanup(downloader.stop)

    def fake_call(self, method, fields=None, files=None, timeout=30):
        from src.attendance.telegram_storage import TelegramStorageError

        self.calls.append((method, fields, files))
        if self.telegram_down and method in ("sendPhoto", "sendMediaGroup"):
            raise TelegramStorageError("Telegram недоступен")
        if method == "sendMediaGroup":
            return [
                {"message_id": 10 + i, "photo": [{"file_id": f"small{i}"}, {"file_id": f"big{i}"}]}
                for i, _ in enumerate(fields["media"])
            ]
        if method == "sendPhoto":
            return {"message_id": 30, "photo": [{"file_id": "single"}]}
        if method == "getMe":
            return {"username": "qoima_bot"}
        return True

    def check_in(self, *args, **kwargs):
        # the push runs on commit; TestCase never commits, so run it explicitly
        with self.captureOnCommitCallbacks(execute=True):
            return super().check_in(*args, **kwargs)

    def link_channel(self):
        response = self.client.post(
            "/api/telegram/webhook/",
            {
                "update_id": 1,
                "my_chat_member": {
                    "chat": {"id": -100123, "type": "channel", "title": "Qoima · Отметки"},
                    "new_chat_member": {"status": "administrator"},
                },
            },
            format="json",
        )
        self.assertEqual(response.status_code, 200)

    def test_bot_made_admin_links_the_channel(self):
        from src.attendance.models import AttendanceTelegramChannel

        self.link_channel()

        channel = AttendanceTelegramChannel.current()
        self.assertEqual((channel.chat_id, channel.title), (-100123, "Qoima · Отметки"))
        self.assertIn("sendMessage", [c[0] for c in self.calls])

    def test_first_channel_post_links_when_none_is_linked(self):
        from src.attendance.models import AttendanceTelegramChannel

        self.client.post(
            "/api/telegram/webhook/",
            {"update_id": 2, "channel_post": {"chat": {"id": -100555, "type": "channel", "title": "Фото"}, "text": "привет"}},
            format="json",
        )
        self.assertEqual(AttendanceTelegramChannel.current().chat_id, -100555)

    def test_check_in_photos_move_to_telegram_and_still_open(self):
        self.link_channel()

        response = self.check_in(self.alice, utc(2026, 12, 18, 4, 50))

        record = AttendanceRecord.objects.get(id=response.data["id"])
        self.assertEqual((record.tg_photo_file_id, record.tg_screenshot_file_id), ("big0", "big1"))
        self.assertFalse(record.check_in_photo)
        self.assertFalse(record.check_in_screenshot)
        self.assertEqual(list(Path(self.private_root).rglob("*.*")), [])
        sent = [c for c in self.calls if c[0] == "sendMediaGroup"][0]
        self.assertEqual(sent[1]["chat_id"], -100123)
        self.assertIn("Алия Ахметова", sent[1]["media"][0]["caption"])

        self.client.force_authenticate(self.bob)
        listed = self.client.get(f"/api/attendance/{record.id}/")
        photo = self.client.get(f"/api/attendance/{record.id}/photo/")
        self.assertTrue(listed.data["has_photo"] and listed.data["has_screenshot"])
        self.assertEqual(photo.status_code, 200)
        self.assertEqual(photo.content, b"\xff\xd8\xfftelegram")
        self.download.assert_called_with("big0")

    def test_check_out_captures_go_to_the_channel_as_a_separate_post(self):
        self.link_channel()
        record_id = self.check_in(self.alice, utc(2026, 12, 18, 4, 50)).data["id"]

        with self.captureOnCommitCallbacks(execute=True):
            self.check_out(self.alice, utc(2026, 12, 18, 13, 30), summary="Собрал стенд")

        record = AttendanceRecord.objects.get(id=record_id)
        self.assertEqual((record.tg_out_photo_file_id, record.tg_out_screenshot_file_id), ("big0", "big1"))
        self.assertFalse(record.check_out_photo)
        self.assertEqual(list(Path(self.private_root).rglob("*.*")), [])
        groups = [c[1] for c in self.calls if c[0] == "sendMediaGroup"]
        self.assertEqual(len(groups), 2)
        caption = groups[1]["media"][0]["caption"]
        self.assertIn("уход 18:30", caption)
        self.assertIn("Собрал стенд", caption)
        self.client.force_authenticate(self.bob)
        self.assertEqual(self.client.get(f"/api/attendance/{record_id}/out-photo/").status_code, 200)
        self.download.assert_called_with("big0")

    def test_telegram_down_keeps_photos_on_server_and_retries_later(self):
        from src.attendance import telegram_storage

        self.link_channel()
        self.telegram_down = True

        response = self.check_in(self.alice, utc(2026, 12, 18, 4, 50))

        record = AttendanceRecord.objects.get(id=response.data["id"])
        self.assertTrue(record.check_in_photo)
        self.assertIn("недоступен", record.tg_sync_error)
        self.client.force_authenticate(self.alice)
        self.assertEqual(self.client.get(f"/api/attendance/{record.id}/photo/").status_code, 200)

        self.telegram_down = False
        self.assertEqual(telegram_storage.push_pending(), 0)  # too soon to retry
        AttendanceRecord.objects.filter(id=record.id).update(tg_sync_attempted_at=None)
        self.assertEqual(telegram_storage.push_pending(), 1)
        record.refresh_from_db()
        self.assertEqual(record.tg_photo_file_id, "big0")
        self.assertEqual(record.tg_sync_error, "")

    def test_without_channel_photos_stay_on_server(self):
        response = self.check_in(self.alice, utc(2026, 12, 18, 4, 50))

        record = AttendanceRecord.objects.get(id=response.data["id"])
        self.assertTrue(record.check_in_photo)
        self.assertNotIn("sendMediaGroup", [c[0] for c in self.calls])
        self.client.force_authenticate(self.alice)
        with at(utc(2026, 12, 18, 5)):
            today = self.client.get("/api/attendance/today/")
        self.assertFalse(today.data["photo_storage"]["telegram_connected"])
        self.assertEqual(today.data["photo_storage"]["telegram_bot"], "qoima_bot")
        self.assertEqual(today.data["photo_storage"]["pending_on_server"], 1)

    def test_deleting_a_record_removes_its_channel_messages(self):
        self.link_channel()
        response = self.check_in(self.alice, utc(2026, 12, 18, 4, 50))

        self.client.force_authenticate(self.manager)
        self.client.delete(f"/api/attendance/{response.data['id']}/")

        deleted = [c[1] for c in self.calls if c[0] == "deleteMessage"]
        self.assertEqual(deleted, [{"chat_id": -100123, "message_id": 10}, {"chat_id": -100123, "message_id": 11}])


class CheckOutCaptureTests(AttendanceTestBase):
    def test_check_out_stores_photo_and_screenshot_visible_to_team(self):
        record_id = self.check_in(self.alice, utc(2026, 12, 18, 4, 50)).data["id"]

        response = self.check_out(self.alice, utc(2026, 12, 18, 13, 30))

        self.assertEqual(response.status_code, 200, response.data)
        self.assertTrue(response.data["has_out_photo"])
        self.assertTrue(response.data["has_out_screenshot"])
        record = AttendanceRecord.objects.get(id=record_id)
        self.assertIn("-out-photo-", record.check_out_photo.name)
        self.client.force_authenticate(self.bob)
        photo = self.client.get(f"/api/attendance/{record_id}/out-photo/")
        screen = self.client.get(f"/api/attendance/{record_id}/out-screenshot/")
        self.assertEqual((photo.status_code, screen.status_code), (200, 200))
        self.assertEqual(b"".join(photo.streaming_content), JPEG)

    def test_check_out_requires_captures(self):
        self.check_in(self.alice, utc(2026, 12, 18, 4, 50))

        response = self.check_out(self.alice, utc(2026, 12, 18, 13, 30), captures=False)

        self.assertEqual(response.status_code, 400)
        self.assertIn("photo", response.data)
        self.assertIn("screenshot", response.data)
        self.assertIsNone(AttendanceRecord.objects.get(user=self.alice).check_out_at)

    def test_deleting_a_record_removes_check_out_files(self):
        record_id = self.check_in(self.alice, utc(2026, 12, 18, 4, 50)).data["id"]
        self.check_out(self.alice, utc(2026, 12, 18, 13, 30))

        self.client.force_authenticate(self.manager)
        self.client.delete(f"/api/attendance/{record_id}/")

        self.assertEqual(list(Path(self.private_root).rglob("*.*")), [])
