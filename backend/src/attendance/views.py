import json
from collections import defaultdict

from django.conf import settings
from django.db import IntegrityError, transaction
from django.http import FileResponse, Http404, HttpResponse
from django.utils import timezone
from django.utils.dateparse import parse_date
from rest_framework import mixins, permissions, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from src.attendance import telegram_storage
from src.attendance.models import AttendanceRecord
from src.attendance.sheet_import import (
    SheetImportError,
    apply_import,
    candidate_users,
    parse_attendance_sheet,
    plan_import,
)
from src.attendance.serializers import (
    AbsenceSerializer,
    AttendanceRecordSerializer,
    CheckInSerializer,
    CheckOutSerializer,
    ConfirmSerializer,
    ManagerRecordUpdateSerializer,
    OwnRecordUpdateSerializer,
    display_name,
)
from src.attendance.services import (
    arrival_status,
    can_manage_attendance,
    can_use_attendance,
    image_content_type,
    local_today,
    open_record_for_check_out,
    team_members,
)

MANAGER_ACTIONS = {"destroy", "confirm", "import_sheet"}


class AttendancePermission(permissions.BasePermission):
    message = "Отметки доступны только сотрудникам."

    def has_permission(self, request, view):
        if not can_use_attendance(request.user):
            return False
        if view.action in MANAGER_ACTIONS:
            return can_manage_attendance(request.user)
        return True

    def has_object_permission(self, request, view, obj):
        # The whole team sees everyone's records and captures; only the owner
        # (or a manager) may change one.
        if request.method in permissions.SAFE_METHODS:
            return True
        return obj.user_id == request.user.id or can_manage_attendance(request.user)


class AttendanceViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.UpdateModelMixin,
    mixins.DestroyModelMixin,
    viewsets.GenericViewSet,
):
    """
    Daily attendance: check-in with a camera photo and a screenshot,
    check-out with what was done, absences, and manager review.
    Every employee sees the whole team's records (times, reports, captures);
    managers additionally confirm, correct and delete.
    """

    serializer_class = AttendanceRecordSerializer
    permission_classes = (AttendancePermission,)
    http_method_names = ("get", "post", "patch", "delete", "head", "options")

    # --- queryset -----------------------------------------------------------

    def get_queryset(self):
        return AttendanceRecord.objects.select_related("user", "confirmed_by")

    def filter_queryset(self, queryset):
        params = self.request.query_params
        if params.get("user"):
            queryset = queryset.filter(user_id=params["user"])
        if params.get("status"):
            queryset = queryset.filter(status=params["status"])
        from_date = parse_date(params.get("from_date") or "")
        to_date = parse_date(params.get("to_date") or "")
        if from_date:
            queryset = queryset.filter(date__gte=from_date)
        if to_date:
            queryset = queryset.filter(date__lte=to_date)
        return queryset

    # --- edits --------------------------------------------------------------

    def get_serializer_class(self):
        if self.action == "partial_update":
            if can_manage_attendance(self.request.user):
                return ManagerRecordUpdateSerializer
            return OwnRecordUpdateSerializer
        return super().get_serializer_class()

    def update(self, request, *args, **kwargs):
        kwargs["partial"] = True
        super().update(request, *args, **kwargs)
        record = self.get_object()
        return Response(AttendanceRecordSerializer(record).data)

    def perform_destroy(self, instance):
        captures = [stored for _, stored in instance.local_captures()]
        instance.delete()
        for stored in captures:
            stored.delete(save=False)
        if instance.tg_message_ids:
            telegram_storage.delete_messages(instance)

    # --- employee flow ------------------------------------------------------

    @action(detail=False, methods=["get"])
    def today(self, request):
        today = local_today()
        record = (
            AttendanceRecord.objects.select_related("user", "confirmed_by")
            .filter(user=request.user, date=today)
            .first()
        )
        pending = open_record_for_check_out(request.user)
        if pending is not None and pending.date == today:
            pending = None

        # photos still on the server move to Telegram a few at a time
        photo_storage = telegram_storage.storage_status()
        if photo_storage["telegram_connected"] and photo_storage["pending_on_server"]:
            telegram_storage.push_pending_in_background(limit=5)

        today_records = {
            r.user_id: r
            for r in AttendanceRecord.objects.select_related("user", "confirmed_by").filter(
                date=today
            )
        }
        team = []
        for member in team_members():
            member_record = today_records.get(member.id)
            team.append(
                {
                    "user": member.id,
                    "user_name": display_name(member),
                    "position": getattr(getattr(member, "employee", None), "role", ""),
                    "record": (
                        AttendanceRecordSerializer(member_record).data
                        if member_record
                        else None
                    ),
                }
            )
        return Response(
            {
                "date": today.isoformat(),
                "record": AttendanceRecordSerializer(record).data if record else None,
                "pending_check_out": (
                    AttendanceRecordSerializer(pending).data if pending else None
                ),
                "can_manage": can_manage_attendance(request.user),
                "late_after": settings.ATTENDANCE_LATE_AFTER,
                "time_zone": settings.ATTENDANCE_TIME_ZONE,
                "team": team,
                "photo_storage": photo_storage,
            }
        )

    @action(detail=False, methods=["post"], url_path="check-in")
    def check_in(self, request):
        serializer = CheckInSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        today = local_today()
        if AttendanceRecord.objects.filter(user=request.user, date=today).exists():
            raise ValidationError({"detail": "Сегодня вы уже отметились."})

        now = timezone.now()
        record = AttendanceRecord(
            user=request.user,
            date=today,
            status=arrival_status(now, data["remote"]),
            check_in_at=now,
            comment=data["comment"].strip(),
            check_in_photo=data["photo"],
            check_in_screenshot=data["screenshot"],
        )
        try:
            with transaction.atomic():
                record.save()
                transaction.on_commit(
                    lambda: telegram_storage.push_pending_in_background(
                        limit=1, record_ids=[record.id]
                    )
                )
        except IntegrityError:
            for stored in (record.check_in_photo, record.check_in_screenshot):
                if stored:
                    stored.delete(save=False)
            raise ValidationError({"detail": "Сегодня вы уже отметились."})

        return Response(
            AttendanceRecordSerializer(record).data, status=status.HTTP_201_CREATED
        )

    @action(detail=False, methods=["post"], url_path="check-out")
    def check_out(self, request):
        serializer = CheckOutSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        record = open_record_for_check_out(request.user)
        if record is None:
            raise ValidationError({"detail": "Нет открытой отметки прихода."})

        record.check_out_at = timezone.now()
        record.work_summary = data["work_summary"]
        old = [record.check_out_photo, record.check_out_screenshot]
        record.check_out_photo = data["photo"]
        record.check_out_screenshot = data["screenshot"]
        record.tg_out_photo_file_id = ""
        record.tg_out_screenshot_file_id = ""
        record.tg_sync_attempted_at = None  # new files: push them right away
        fields = [
            "tg_sync_attempted_at",
            "check_out_at",
            "work_summary",
            "check_out_photo",
            "check_out_screenshot",
            "tg_out_photo_file_id",
            "tg_out_screenshot_file_id",
            "updated_at",
        ]
        if "comment" in data:
            record.comment = data["comment"].strip()
            fields.append("comment")
        with transaction.atomic():
            record.save(update_fields=fields)
            transaction.on_commit(
                lambda: telegram_storage.push_pending_in_background(
                    limit=1, record_ids=[record.id]
                )
            )
        for stored in old:
            if stored:
                stored.delete(save=False)
        return Response(AttendanceRecordSerializer(record).data)

    @action(detail=False, methods=["post"])
    def absence(self, request):
        serializer = AbsenceSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        day = data.get("date") or local_today()

        try:
            with transaction.atomic():
                record = AttendanceRecord.objects.create(
                    user=request.user,
                    date=day,
                    status=data["status"],
                    comment=data["comment"],
                )
        except IntegrityError:
            raise ValidationError({"detail": "На этот день отметка уже есть."})

        return Response(
            AttendanceRecordSerializer(record).data, status=status.HTTP_201_CREATED
        )

    # --- manager review -----------------------------------------------------

    @action(detail=True, methods=["post"])
    def confirm(self, request, pk=None):
        record = self.get_object()
        serializer = ConfirmSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        if serializer.validated_data["confirmed"]:
            record.confirmed_by = request.user
            record.confirmed_at = timezone.now()
        else:
            record.confirmed_by = None
            record.confirmed_at = None
        record.save(update_fields=["confirmed_by", "confirmed_at", "updated_at"])
        return Response(AttendanceRecordSerializer(record).data)

    @action(detail=False, methods=["post"], url_path="import-sheet")
    def import_sheet(self, request):
        """Old Google Sheet (.xlsx) → records. commit=false only previews."""
        upload = request.FILES.get("file")
        if upload is None:
            raise ValidationError({"detail": "Прикрепите файл таблицы .xlsx."})
        try:
            mapping = json.loads(request.data.get("mapping") or "{}")
        except ValueError:
            raise ValidationError({"detail": "Неверное сопоставление сотрудников."})
        if not isinstance(mapping, dict):
            raise ValidationError({"detail": "Неверное сопоставление сотрудников."})
        mapping = {
            str(k): (int(v) if isinstance(v, (int, str)) and str(v).isdigit() else None)
            for k, v in mapping.items()
        }
        commit = str(request.data.get("commit", "")).lower() in ("1", "true", "yes")

        try:
            rows = parse_attendance_sheet(upload)
        except SheetImportError as exc:
            raise ValidationError({"detail": str(exc)})

        users = candidate_users()
        people, plan = plan_import(rows, mapping, users)
        created = apply_import(plan, request.user) if commit else 0
        if created:
            telegram_storage.push_pending_in_background()
        labels = dict(AttendanceRecord.Status.choices)

        def hhmm(value):
            return value.strftime("%H:%M") if value else None

        return Response(
            {
                "committed": commit,
                "created": created,
                "users": [{"id": u.id, "name": display_name(u)} for u in users],
                "people": [
                    {
                        "name": name,
                        "user": user.id if user else None,
                        "rows": sum(1 for r, *_ in plan if r.name == name),
                    }
                    for name, user in people.items()
                ],
                "rows": [
                    {
                        "row": row.row,
                        "date": row.date.isoformat(),
                        "name": row.name,
                        "user_name": display_name(user) if user else None,
                        "status": status,
                        "status_label": labels.get(status) if status else None,
                        "check_in": hhmm(row.check_in),
                        "check_out": hhmm(row.check_out),
                        "confirmed": row.confirmed,
                        "has_photo": row.photo is not None,
                        "work_summary": row.summary,
                        "action": action,
                        "problems": row.problems,
                    }
                    for row, user, status, action in plan
                ],
            }
        )

    @action(detail=False, methods=["get"])
    def summary(self, request):
        records = self.filter_queryset(self.get_queryset())
        statuses = [choice for choice, _ in AttendanceRecord.Status.choices]

        def empty_row():
            row = {key: 0 for key in statuses}
            row.update(total=0, confirmed=0, hours=0.0)
            return row

        totals = empty_row()
        per_user = defaultdict(empty_row)
        names = {}

        for record in records:
            hours = record.worked_hours or 0.0
            for row in (totals, per_user[record.user_id]):
                row[record.status] += 1
                row["total"] += 1
                row["hours"] += hours
                if record.confirmed_at:
                    row["confirmed"] += 1
            names[record.user_id] = display_name(record.user)

        totals["hours"] = round(totals["hours"], 1)
        by_user = []
        for user_id, row in per_user.items():
            row["hours"] = round(row["hours"], 1)
            by_user.append({"user": user_id, "user_name": names[user_id], **row})
        by_user.sort(key=lambda row: row["user_name"].lower())

        return Response({"totals": totals, "by_user": by_user})

    # --- private files ------------------------------------------------------

    @action(detail=True, methods=["get"])
    def photo(self, request, pk=None):
        record = self.get_object()
        return self._stream(record.check_in_photo, record.tg_photo_file_id)

    @action(detail=True, methods=["get"])
    def screenshot(self, request, pk=None):
        record = self.get_object()
        return self._stream(record.check_in_screenshot, record.tg_screenshot_file_id)

    @action(detail=True, methods=["get"], url_path="out-photo")
    def out_photo(self, request, pk=None):
        record = self.get_object()
        return self._stream(record.check_out_photo, record.tg_out_photo_file_id)

    @action(detail=True, methods=["get"], url_path="out-screenshot")
    def out_screenshot(self, request, pk=None):
        record = self.get_object()
        return self._stream(record.check_out_screenshot, record.tg_out_screenshot_file_id)

    def _stream(self, stored, telegram_file_id=""):
        if not stored and telegram_file_id:
            try:
                data = telegram_storage.download(telegram_file_id)
            except telegram_storage.TelegramStorageError as exc:
                return Response({"detail": str(exc)}, status=status.HTTP_502_BAD_GATEWAY)
            response = HttpResponse(data, content_type="image/jpeg")
            response["Cache-Control"] = "private, max-age=86400"
            response["X-Content-Type-Options"] = "nosniff"
            return response
        if not stored:
            raise Http404
        try:
            handle = stored.open("rb")
        except FileNotFoundError:
            raise Http404
        response = FileResponse(handle, content_type=image_content_type(stored.name))
        response["Cache-Control"] = "private, max-age=300"
        response["X-Content-Type-Options"] = "nosniff"
        return response

    def check_object_permissions(self, request, obj):
        super().check_object_permissions(request, obj)
        if (
            self.action == "partial_update"
            and obj.user_id == request.user.id
            and not can_manage_attendance(request.user)
            and obj.confirmed_at is not None
        ):
            raise PermissionDenied("Подтверждённую отметку может менять только руководитель.")
