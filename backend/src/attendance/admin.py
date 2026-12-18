from django.contrib import admin

from src.attendance.models import AttendanceRecord


@admin.register(AttendanceRecord)
class AttendanceRecordAdmin(admin.ModelAdmin):
    list_display = ("user", "date", "status", "check_in_at", "check_out_at", "confirmed_at")
    list_filter = ("status", "date")
    search_fields = ("user__username", "user__first_name", "user__last_name", "work_summary")
    ordering = ("-date",)
    # Selfies and screenshots are private files: view them through the CRM, not here.
    exclude = ("check_in_photo", "check_in_screenshot")
    raw_id_fields = ("user", "confirmed_by")
