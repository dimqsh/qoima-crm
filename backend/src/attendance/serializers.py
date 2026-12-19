from rest_framework import serializers

from src.attendance.models import AttendanceRecord
from src.attendance.services import local_today, validate_capture


def display_name(user):
    if user is None:
        return ""
    return user.get_full_name().strip() or user.username


class AttendanceRecordSerializer(serializers.ModelSerializer):
    user_name = serializers.SerializerMethodField()
    status_label = serializers.CharField(source="get_status_display", read_only=True)
    worked_hours = serializers.FloatField(read_only=True)
    has_photo = serializers.SerializerMethodField()
    has_screenshot = serializers.SerializerMethodField()
    has_out_photo = serializers.BooleanField(read_only=True)
    has_out_screenshot = serializers.BooleanField(read_only=True)
    is_open = serializers.SerializerMethodField()
    confirmed = serializers.SerializerMethodField()
    confirmed_by_name = serializers.SerializerMethodField()

    class Meta:
        model = AttendanceRecord
        fields = (
            "id",
            "user",
            "user_name",
            "date",
            "status",
            "status_label",
            "check_in_at",
            "check_out_at",
            "worked_hours",
            "has_photo",
            "has_screenshot",
            "has_out_photo",
            "has_out_screenshot",
            "is_open",
            "work_summary",
            "comment",
            "confirmed",
            "confirmed_by_name",
            "confirmed_at",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields

    def get_user_name(self, obj):
        return display_name(obj.user)

    def get_has_photo(self, obj):
        return obj.has_photo

    def get_has_screenshot(self, obj):
        return obj.has_screenshot

    def get_is_open(self, obj):
        return obj.check_in_at is not None and obj.check_out_at is None

    def get_confirmed(self, obj):
        return obj.confirmed_at is not None

    def get_confirmed_by_name(self, obj):
        return display_name(obj.confirmed_by)


class CheckInSerializer(serializers.Serializer):
    photo = serializers.FileField()
    screenshot = serializers.FileField()
    remote = serializers.BooleanField(default=False)
    comment = serializers.CharField(required=False, allow_blank=True, default="")

    def validate_photo(self, value):
        return validate_capture(value, "Фото с камеры")

    def validate_screenshot(self, value):
        return validate_capture(value, "Скриншот экрана")


class CheckOutSerializer(serializers.Serializer):
    work_summary = serializers.CharField()
    comment = serializers.CharField(required=False, allow_blank=True)
    photo = serializers.FileField()
    screenshot = serializers.FileField()

    def validate_photo(self, value):
        return validate_capture(value, "Фото с камеры")

    def validate_screenshot(self, value):
        return validate_capture(value, "Скриншот экрана")

    def validate_work_summary(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Опишите, что было сделано за день.")
        return value


class AbsenceSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=AttendanceRecord.ABSENCE_STATUSES)
    date = serializers.DateField(required=False)
    comment = serializers.CharField()

    def validate_date(self, value):
        if value < local_today():
            raise serializers.ValidationError(
                "Прошедшие дни может отметить только руководитель."
            )
        return value

    def validate_comment(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Укажите причину.")
        return value


class OwnRecordUpdateSerializer(serializers.ModelSerializer):
    """What an employee may change in their own record."""

    class Meta:
        model = AttendanceRecord
        fields = ("work_summary", "comment")


class ManagerRecordUpdateSerializer(serializers.ModelSerializer):
    """Corrections by someone who manages attendance."""

    class Meta:
        model = AttendanceRecord
        fields = ("status", "check_in_at", "check_out_at", "work_summary", "comment")

    def validate(self, attrs):
        check_in = attrs.get("check_in_at", self.instance.check_in_at)
        check_out = attrs.get("check_out_at", self.instance.check_out_at)
        if check_out and not check_in:
            raise serializers.ValidationError(
                {"check_out_at": "Нельзя указать уход без прихода."}
            )
        if check_in and check_out and check_out <= check_in:
            raise serializers.ValidationError(
                {"check_out_at": "Уход должен быть позже прихода."}
            )
        return attrs


class ConfirmSerializer(serializers.Serializer):
    confirmed = serializers.BooleanField(default=True)
