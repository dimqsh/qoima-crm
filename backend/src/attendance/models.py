import os
import uuid
from pathlib import PurePosixPath

from django.conf import settings
from django.core.files.storage import FileSystemStorage
from django.db import models


class PrivateFileSystemStorage(FileSystemStorage):
    """Storage outside MEDIA_ROOT: nginx never serves it, only our API does.

    The root is read from settings on every access (not cached at import),
    so it follows PRIVATE_MEDIA_ROOT, including overrides in tests.
    """

    @property
    def base_location(self):
        return str(settings.PRIVATE_MEDIA_ROOT)

    @property
    def location(self):
        return os.path.abspath(self.base_location)


def private_storage():
    return PrivateFileSystemStorage()


def _capture_path(instance, filename, kind):
    ext = PurePosixPath(filename).suffix.lower() or ".jpg"
    return (
        f"attendance/{instance.date:%Y/%m}/"
        f"{instance.user_id}-{instance.date:%d}-{kind}-{uuid.uuid4().hex[:8]}{ext}"
    )


def upload_check_in_photo(instance, filename):
    return _capture_path(instance, filename, "photo")


def upload_check_in_screenshot(instance, filename):
    return _capture_path(instance, filename, "screen")


def upload_check_out_photo(instance, filename):
    return _capture_path(instance, filename, "out-photo")


def upload_check_out_screenshot(instance, filename):
    return _capture_path(instance, filename, "out-screen")


class AttendanceRecord(models.Model):
    """One employee's workday: arrival, departure, proof and what was done."""

    class Status(models.TextChoices):
        PRESENT = "present", "Присутствует"
        LATE = "late", "Опоздал"
        REMOTE = "remote", "Удалённо"
        ABSENT = "absent", "Отсутствует"
        SICK = "sick", "Больничный"
        VACATION = "vacation", "Отпуск"

    WORKING_STATUSES = (Status.PRESENT, Status.LATE, Status.REMOTE)
    ABSENCE_STATUSES = (Status.ABSENT, Status.SICK, Status.VACATION)

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="attendance_records",
    )
    # Workday in the company's local time zone (settings.ATTENDANCE_TIME_ZONE).
    date = models.DateField(db_index=True)
    status = models.CharField(max_length=12, choices=Status.choices, db_index=True)
    check_in_at = models.DateTimeField(null=True, blank=True)
    check_out_at = models.DateTimeField(null=True, blank=True)
    check_in_photo = models.FileField(
        storage=private_storage,
        upload_to=upload_check_in_photo,
        blank=True,
        max_length=255,
    )
    check_in_screenshot = models.FileField(
        storage=private_storage,
        upload_to=upload_check_in_screenshot,
        blank=True,
        max_length=255,
    )
    check_out_photo = models.FileField(
        storage=private_storage,
        upload_to=upload_check_out_photo,
        blank=True,
        max_length=255,
    )
    check_out_screenshot = models.FileField(
        storage=private_storage,
        upload_to=upload_check_out_screenshot,
        blank=True,
        max_length=255,
    )
    # Captures moved to the Telegram channel: the server keeps only these ids
    # and drops its own copy (see src.attendance.telegram_storage).
    tg_photo_file_id = models.CharField(max_length=255, blank=True, default="")
    tg_screenshot_file_id = models.CharField(max_length=255, blank=True, default="")
    tg_out_photo_file_id = models.CharField(max_length=255, blank=True, default="")
    tg_out_screenshot_file_id = models.CharField(max_length=255, blank=True, default="")
    tg_message_ids = models.JSONField(blank=True, default=list)
    tg_sync_attempted_at = models.DateTimeField(null=True, blank=True)
    tg_sync_error = models.CharField(max_length=255, blank=True, default="")
    work_summary = models.TextField(blank=True, default="")
    comment = models.TextField(blank=True, default="")
    confirmed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="confirmed_attendance_records",
    )
    confirmed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-date", "-check_in_at", "-id")
        constraints = [
            models.UniqueConstraint(
                fields=("user", "date"),
                name="attendance_one_record_per_user_per_day",
            ),
        ]

    def __str__(self):
        return f"{self.user} — {self.date:%d.%m.%Y} ({self.get_status_display()})"

    @property
    def has_photo(self):
        return bool(self.check_in_photo) or bool(self.tg_photo_file_id)

    @property
    def has_screenshot(self):
        return bool(self.check_in_screenshot) or bool(self.tg_screenshot_file_id)

    @property
    def has_out_photo(self):
        return bool(self.check_out_photo) or bool(self.tg_out_photo_file_id)

    @property
    def has_out_screenshot(self):
        return bool(self.check_out_screenshot) or bool(self.tg_out_screenshot_file_id)

    def local_captures(self):
        """(field name, stored file) for every capture still on the server."""
        return [
            (field, getattr(self, field))
            for field in ("check_in_photo", "check_in_screenshot", "check_out_photo", "check_out_screenshot")
            if getattr(self, field)
        ]

    @property
    def worked_hours(self):
        if not self.check_in_at or not self.check_out_at:
            return None
        seconds = (self.check_out_at - self.check_in_at).total_seconds()
        return round(max(seconds, 0) / 3600, 2)


class AttendanceTelegramChannel(models.Model):
    """The private channel the CRM bot posts check-in photos to (one row).

    Linked automatically when the bot is made an admin of a channel, or by the
    first post in a channel while none is linked.
    """

    chat_id = models.BigIntegerField(unique=True)
    title = models.CharField(max_length=255, blank=True, default="")
    connected_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.title or str(self.chat_id)

    @classmethod
    def current(cls):
        return cls.objects.order_by("-connected_at").first()
