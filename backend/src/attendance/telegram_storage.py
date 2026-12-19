"""Check-in photos live in a private Telegram channel, not on the server.

Flow: a check-in saves its photo and screenshot locally (so nothing is lost),
then the CRM bot posts them to the linked channel; once Telegram has them the
record keeps only the file ids and the local copies are deleted. If Telegram is
unreachable the files stay on the server and are pushed on a later attempt.
Viewing a capture downloads it back from Telegram through the bot.
"""

import json
import logging
import threading
import uuid
from datetime import timedelta
from urllib import error, request

from django.conf import settings
from django.core.cache import cache
from django.db import close_old_connections
from django.db.models import Q
from django.utils import timezone

from src.attendance.models import AttendanceRecord, AttendanceTelegramChannel

log = logging.getLogger(__name__)

API = "https://api.telegram.org"
RETRY_AFTER = timedelta(minutes=10)


class TelegramStorageError(Exception):
    pass


# --------------------------------------------------------------------------
# Bot API
# --------------------------------------------------------------------------

def _token():
    token = getattr(settings, "TELEGRAM_BOT_TOKEN", "")
    if not token:
        raise TelegramStorageError("TELEGRAM_BOT_TOKEN не задан на сервере.")
    return token


def _multipart(fields, files):
    boundary = uuid.uuid4().hex
    parts = []
    for name, value in fields.items():
        parts.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode()
        )
    for name, (filename, data) in files.items():
        parts.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"; filename="{filename}"\r\n'
            f"Content-Type: application/octet-stream\r\n\r\n".encode()
            + data
            + b"\r\n"
        )
    parts.append(f"--{boundary}--\r\n".encode())
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def call(method, fields=None, files=None, timeout=30):
    """POST to the Bot API; returns `result` or raises TelegramStorageError."""
    fields = {k: (json.dumps(v) if isinstance(v, (list, dict)) else v) for k, v in (fields or {}).items()}
    if files:
        body, content_type = _multipart(fields, files)
    else:
        body, content_type = json.dumps(fields).encode(), "application/json"
    req = request.Request(
        f"{API}/bot{_token()}/{method}",
        data=body,
        headers={"Content-Type": content_type},
        method="POST",
    )
    try:
        with request.urlopen(req, timeout=timeout) as response:
            payload = json.loads(response.read().decode())
    except error.HTTPError as exc:
        try:
            payload = json.loads(exc.read().decode())
        except ValueError:
            raise TelegramStorageError(f"Telegram ответил {exc.code}.") from exc
    except (error.URLError, TimeoutError, OSError) as exc:
        raise TelegramStorageError(f"Telegram недоступен: {exc}") from exc
    if not payload.get("ok"):
        raise TelegramStorageError(payload.get("description") or "Telegram отклонил запрос.")
    return payload["result"]


def download(file_id):
    """Bytes of a file stored in Telegram (the file path is cached ~50 min)."""
    key = f"attendance:tg-path:{file_id}"
    path = cache.get(key)
    if not path:
        path = call("getFile", {"file_id": file_id}, timeout=15)["file_path"]
        cache.set(key, path, 50 * 60)
    try:
        with request.urlopen(f"{API}/file/bot{_token()}/{path}", timeout=30) as response:
            return response.read()
    except (error.URLError, TimeoutError, OSError) as exc:
        cache.delete(key)
        raise TelegramStorageError(f"Не удалось скачать фото из Telegram: {exc}") from exc


def bot_username():
    if not getattr(settings, "TELEGRAM_BOT_TOKEN", ""):
        return ""
    name = cache.get("attendance:tg-bot-username")
    if name is None:
        try:
            name = call("getMe", timeout=5).get("username", "")
        except TelegramStorageError:
            name = ""
        cache.set("attendance:tg-bot-username", name, 6 * 3600)
    return name


# --------------------------------------------------------------------------
# Channel linking (called from the bot webhook)
# --------------------------------------------------------------------------

def handle_channel_update(update):
    """Link/unlink the photo channel. Returns a short note if the update was ours."""
    member = update.get("my_chat_member")
    if member and (member.get("chat") or {}).get("type") == "channel":
        chat = member["chat"]
        state = (member.get("new_chat_member") or {}).get("status")
        if state == "administrator":
            _link(chat)
            return "attendance channel linked"
        if state in ("left", "kicked", "member", "restricted"):
            AttendanceTelegramChannel.objects.filter(chat_id=chat["id"]).delete()
            return "attendance channel unlinked"
        return "attendance channel ignored"

    post = update.get("channel_post")
    if post:
        chat = post.get("chat") or {}
        current = AttendanceTelegramChannel.current()
        if current is None:
            _link(chat)
            return "attendance channel linked"
        if current.chat_id == chat.get("id"):
            return "attendance channel post"
        return "attendance channel ignored"
    return None


def _link(chat):
    AttendanceTelegramChannel.objects.exclude(chat_id=chat["id"]).delete()
    AttendanceTelegramChannel.objects.update_or_create(
        chat_id=chat["id"], defaults={"title": chat.get("title", "")}
    )
    try:
        call(
            "sendMessage",
            {
                "chat_id": chat["id"],
                "text": "✅ Канал подключён к Qoima CRM: сюда будут приходить фото и снимки экрана при отметке прихода.",
            },
            timeout=10,
        )
    except TelegramStorageError as exc:
        log.warning("attendance channel greeting failed: %s", exc)
    # move photos already on the server
    push_pending_in_background()


# --------------------------------------------------------------------------
# Pushing captures to the channel
# --------------------------------------------------------------------------

# (phase, [(capture kind, local file field, telegram file id field)])
PHASES = (
    ("in", [
        ("photo", "check_in_photo", "tg_photo_file_id"),
        ("screenshot", "check_in_screenshot", "tg_screenshot_file_id"),
    ]),
    ("out", [
        ("out_photo", "check_out_photo", "tg_out_photo_file_id"),
        ("out_screenshot", "check_out_screenshot", "tg_out_screenshot_file_id"),
    ]),
)


def _caption(record, phase="in"):
    from src.attendance.serializers import display_name
    from src.attendance.services import company_tz

    parts = [display_name(record.user), record.date.strftime("%d.%m.%Y")]
    if phase == "out":
        if record.check_out_at:
            parts.append("уход " + record.check_out_at.astimezone(company_tz()).strftime("%H:%M"))
        if record.worked_hours is not None:
            parts.append(f"{record.worked_hours:g} ч")
        caption = " · ".join(parts)
        if record.work_summary:
            caption += f"\nСделано: {record.work_summary}"
        return caption[:1000]
    if record.check_in_at:
        parts.append("приход " + record.check_in_at.astimezone(company_tz()).strftime("%H:%M"))
    parts.append(record.get_status_display())
    caption = " · ".join(parts)
    if record.comment:
        caption += f"\n{record.comment}"
    return caption[:1000]


def _largest(message):
    sizes = message.get("photo") or []
    if sizes:
        return sizes[-1]["file_id"]
    document = message.get("document") or {}
    return document.get("file_id", "")


def push_record(record, channel=None):
    """Post the record's local captures to the channel, then drop the local copies."""
    channel = channel or AttendanceTelegramChannel.current()
    if channel is None:
        raise TelegramStorageError("Telegram-канал для фото не подключён.")

    moved = False
    for phase, kinds in PHASES:
        local = [
            (kind, getattr(record, field), field, tg_field)
            for kind, field, tg_field in kinds
            if getattr(record, field) and not getattr(record, tg_field)
        ]
        if local:
            _push_phase(record, channel, phase, local)
            moved = True
    return moved


def _push_phase(record, channel, phase, local):
    files = {}
    for kind, stored, _, _ in local:
        with stored.open("rb") as fh:
            files[kind] = (f"{kind}.jpg", fh.read())

    caption = _caption(record, phase)
    if len(local) == 1:
        kind = local[0][0]
        messages = [
            call(
                "sendPhoto",
                {"chat_id": channel.chat_id, "caption": caption, "photo": f"attach://{kind}"},
                files,
                timeout=60,
            )
        ]
    else:
        media = [
            {"type": "photo", "media": f"attach://{kind}", **({"caption": caption} if i == 0 else {})}
            for i, (kind, *_) in enumerate(local)
        ]
        messages = call(
            "sendMediaGroup", {"chat_id": channel.chat_id, "media": media}, files, timeout=60
        )

    updated = ["tg_message_ids", "tg_sync_error", "updated_at"]
    for (_, _, _, tg_field), message in zip(local, messages):
        file_id = _largest(message)
        if not file_id:
            raise TelegramStorageError("Telegram не вернул id файла.")
        setattr(record, tg_field, file_id)
        updated.append(tg_field)
    record.tg_message_ids = list(record.tg_message_ids or []) + [
        {"chat_id": channel.chat_id, "message_id": m["message_id"]} for m in messages
    ]
    record.tg_sync_error = ""
    for _, stored, field, _ in local:
        stored.delete(save=False)
        updated.append(field)
    record.save(update_fields=updated)


def local_records():
    """Records with a capture still stored on the server."""
    query = Q()
    for _, kinds in PHASES:
        for _, field, tg_field in kinds:
            query |= Q(**{f"{field}__gt": "", tg_field: ""})
    return AttendanceRecord.objects.filter(query)


def pending_records():
    return local_records().filter(
        Q(tg_sync_attempted_at__isnull=True)
        | Q(tg_sync_attempted_at__lt=timezone.now() - RETRY_AFTER)
    )


def push_pending(limit=20, record_ids=None):
    """Push records whose captures are still on the server. Returns how many moved."""
    channel = AttendanceTelegramChannel.current()
    if channel is None or not getattr(settings, "TELEGRAM_BOT_TOKEN", ""):
        return 0
    queryset = pending_records()
    if record_ids is not None:
        queryset = queryset.filter(id__in=record_ids)
    moved = 0
    for record_id in queryset.order_by("date", "id").values_list("id", flat=True)[:limit]:
        # claim it, so two workers never post the same photos twice
        claimed = pending_records().filter(id=record_id).update(tg_sync_attempted_at=timezone.now())
        if not claimed:
            continue
        record = AttendanceRecord.objects.select_related("user").get(id=record_id)
        try:
            if push_record(record, channel):
                moved += 1
        except TelegramStorageError as exc:
            AttendanceRecord.objects.filter(id=record_id).update(tg_sync_error=str(exc)[:255])
            log.warning("attendance photo push failed for %s: %s", record_id, exc)
            if "чат не найден" in str(exc).lower() or "chat not found" in str(exc).lower():
                break
    return moved


def _run_in_background(target, *args, **kwargs):
    if not getattr(settings, "ATTENDANCE_TELEGRAM_ASYNC", True):
        target(*args, **kwargs)
        return

    def runner():
        close_old_connections()
        try:
            target(*args, **kwargs)
        except Exception:  # never let a background push crash the server
            log.exception("attendance telegram push crashed")
        finally:
            close_old_connections()

    threading.Thread(target=runner, daemon=True).start()


def push_pending_in_background(limit=20, record_ids=None):
    _run_in_background(push_pending, limit=limit, record_ids=record_ids)


def delete_messages(record):
    for ref in record.tg_message_ids or []:
        try:
            call("deleteMessage", ref, timeout=10)
        except TelegramStorageError as exc:
            log.info("could not delete channel message %s: %s", ref, exc)


def storage_status():
    channel = AttendanceTelegramChannel.current()
    return {
        "telegram_connected": channel is not None and bool(getattr(settings, "TELEGRAM_BOT_TOKEN", "")),
        "telegram_channel": channel.title if channel else "",
        "telegram_bot": bot_username(),
        "bot_configured": bool(getattr(settings, "TELEGRAM_BOT_TOKEN", "")),
        "pending_on_server": local_records().count(),
    }
