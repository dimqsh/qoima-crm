from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.conf import settings
from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework import serializers

from core.enums import UserRole
from core.permissions import has_employee_flag
from src.attendance.models import AttendanceRecord

# Magic bytes of the image formats the browser capture produces.
_IMAGE_SIGNATURES = (
    (b"\xff\xd8\xff", "image/jpeg", ".jpg"),
    (b"\x89PNG\r\n\x1a\n", "image/png", ".png"),
)


def company_tz():
    return ZoneInfo(settings.ATTENDANCE_TIME_ZONE)


def local_now():
    return timezone.now().astimezone(company_tz())


def local_today():
    return local_now().date()


def late_after():
    hours, minutes = settings.ATTENDANCE_LATE_AFTER.split(":")
    return time(int(hours), int(minutes))


def arrival_status(check_in_at, remote):
    if remote:
        return AttendanceRecord.Status.REMOTE
    local = check_in_at.astimezone(company_tz())
    # 10:30:59 still counts as 10:30; 10:31 is late.
    if local.time().replace(second=0, microsecond=0) > late_after():
        return AttendanceRecord.Status.LATE
    return AttendanceRecord.Status.PRESENT


def local_datetime(day, at):
    return datetime.combine(day, at, tzinfo=company_tz())


def can_use_attendance(user):
    return bool(
        user
        and user.is_authenticated
        and (user.is_staff or user.is_superuser or user.role == UserRole.EMPLOYEE)
    )


def can_manage_attendance(user):
    return has_employee_flag(user, "attendance_can_manage")


def team_members():
    """Active employees who are expected to check in, ordered by name."""
    return (
        get_user_model()
        .objects.filter(is_active=True, role=UserRole.EMPLOYEE, employee__isnull=False)
        .select_related("employee")
        .order_by("first_name", "last_name", "username")
    )


def open_record_for_check_out(user):
    """The record a check-out closes: today's, else yesterday's (shift past midnight)."""
    today = local_today()
    return (
        AttendanceRecord.objects.filter(
            user=user,
            date__gte=today - timedelta(days=1),
            check_in_at__isnull=False,
            check_out_at__isnull=True,
        )
        .order_by("-date")
        .first()
    )


def validate_capture(upload, label):
    """Accept only real JPEG/PNG images within the size limit."""
    if upload.size > settings.ATTENDANCE_MAX_IMAGE_BYTES:
        limit_mb = settings.ATTENDANCE_MAX_IMAGE_BYTES // (1024 * 1024)
        raise serializers.ValidationError(f"{label}: файл больше {limit_mb} МБ.")

    head = upload.read(16)
    upload.seek(0)
    for signature, content_type, ext in _IMAGE_SIGNATURES:
        if head.startswith(signature):
            upload.name = f"capture{ext}"
            upload.content_type = content_type
            return upload

    raise serializers.ValidationError(f"{label}: нужен снимок в формате JPEG или PNG.")


def image_content_type(path):
    return "image/png" if str(path).lower().endswith(".png") else "image/jpeg"
