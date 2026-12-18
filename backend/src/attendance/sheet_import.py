"""Import of the team's old Google Sheet "Учет посещаемости" (exported as .xlsx).

Parsed with the standard library only: the workbook is a zip of XML parts.
Columns are found by their header text, photos (floating images over the
sheet) are attached to the row and column under their centre.
"""

import posixpath
import re
import zipfile
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from xml.etree import ElementTree as ET

NS = {
    "m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "rel": "http://schemas.openxmlformats.org/package/2006/relationships",
    "xdr": "http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing",
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
}
R_ID = f"{{{NS['r']}}}id"
R_EMBED = f"{{{NS['r']}}}embed"

EMU_PER_POINT = 12700
EMU_PER_PIXEL = 9525
DEFAULT_ROW_HEIGHT_PT = 15.75
DEFAULT_COL_WIDTH_CHARS = 12.63

SHEET_NAME = "Учет посещаемости"

STATUS_BY_LABEL = {
    "присутствует": "present",
    "присутствовал": "present",
    "опоздал": "late",
    "опоздала": "late",
    "удаленно": "remote",
    "отсутствует": "absent",
    "больничный": "sick",
    "отпуск": "vacation",
}

# header text (lower case, prefix) -> field
HEADERS = {
    "дата": "date",
    "фио": "name",
    "статус": "status",
    "время прихода": "check_in",
    "время ухода": "check_out",
    "фото с компа": "photo",
    "фото с рабочего места": "photo_out",
    "подтверждение": "confirmed",
    "причина": "comment",
    "что было сделано": "summary",
}


class SheetImportError(Exception):
    pass


@dataclass
class SheetRow:
    row: int
    date: date
    name: str
    status: str | None
    check_in: time | None
    check_out: time | None
    confirmed: bool
    comment: str
    summary: str
    photo: bytes | None = None
    photo_name: str = ""
    problems: list[str] = field(default_factory=list)


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("ё", "е").replace("Ё", "Е")).strip().lower()


def col_index(ref: str) -> int:
    """'H12' -> 8 (1-based column)."""
    letters = re.match(r"[A-Z]+", ref).group(0)
    n = 0
    for ch in letters:
        n = n * 26 + ord(ch) - 64
    return n


def excel_date(value: str) -> date | None:
    try:
        serial = float(value)
    except ValueError:
        for fmt in ("%d.%m.%Y", "%Y-%m-%d", "%d.%m.%y"):
            try:
                return datetime.strptime(value.strip(), fmt).date()
            except ValueError:
                continue
        return None
    return date(1899, 12, 30) + timedelta(days=int(serial))


def excel_time(value: str) -> time | None:
    """0.4375 -> 10:30; '10:30', '7.00', '7' -> time; anything else -> None."""
    value = value.strip()
    if not value:
        return None
    try:
        number = float(value)
    except ValueError:
        number = None
    if number is not None and 0 <= number < 1:  # a time cell: fraction of a day
        minutes = round(number * 24 * 60) % (24 * 60)
        return time(minutes // 60, minutes % 60)
    match = re.fullmatch(r"(\d{1,2})(?:[:.](\d{2}))?(?::\d{2})?", value)
    if not match:
        return None
    hours, minutes = int(match.group(1)), int(match.group(2) or 0)
    if hours > 24 or minutes > 59:
        return None
    return time(hours % 24, minutes)


class Workbook:
    def __init__(self, fileobj):
        try:
            self.zip = zipfile.ZipFile(fileobj)
        except zipfile.BadZipFile as exc:
            raise SheetImportError("Это не файл .xlsx. Скачайте таблицу: Файл → Скачать → Microsoft Excel.") from exc
        self.shared = self._shared_strings()

    def xml(self, path):
        try:
            return ET.fromstring(self.zip.read(path))
        except KeyError:
            return None

    def rels(self, part):
        folder, name = posixpath.split(part)
        root = self.xml(posixpath.join(folder, "_rels", name + ".rels"))
        if root is None:
            return {}
        return {
            rel.get("Id"): posixpath.normpath(posixpath.join(folder, rel.get("Target")))
            for rel in root.findall("rel:Relationship", NS)
        }

    def _shared_strings(self):
        root = self.xml("xl/sharedStrings.xml")
        if root is None:
            return []
        return ["".join(t.text or "" for t in si.iter(f"{{{NS['m']}}}t")) for si in root.findall("m:si", NS)]

    def sheet_part(self, title):
        book = self.xml("xl/workbook.xml")
        rels = self.rels("xl/workbook.xml")
        sheets = book.findall("m:sheets/m:sheet", NS)
        for sheet in sheets:
            if normalize(sheet.get("name", "")) == normalize(title):
                return rels[sheet.get(R_ID)]
        raise SheetImportError(f"В файле нет листа «{title}».")

    def cells(self, part):
        """{(row, col): text} plus row heights (pt) and column widths (chars)."""
        root = self.xml(part)
        values, heights, widths = {}, {}, {}
        fmt = root.find("m:sheetFormatPr", NS)
        default_h = float(fmt.get("defaultRowHeight", DEFAULT_ROW_HEIGHT_PT)) if fmt is not None else DEFAULT_ROW_HEIGHT_PT
        default_w = float(fmt.get("defaultColWidth", DEFAULT_COL_WIDTH_CHARS)) if fmt is not None else DEFAULT_COL_WIDTH_CHARS
        for col in root.findall("m:cols/m:col", NS):
            for i in range(int(col.get("min")), int(col.get("max")) + 1):
                widths[i] = float(col.get("width", default_w))
        for row in root.findall("m:sheetData/m:row", NS):
            r = int(row.get("r"))
            if row.get("ht"):
                heights[r] = float(row.get("ht"))
            for cell in row.findall("m:c", NS):
                kind = cell.get("t")
                v = cell.find("m:v", NS)
                if kind == "s" and v is not None:
                    text = self.shared[int(v.text)]
                elif kind == "inlineStr":
                    text = "".join(t.text or "" for t in cell.iter(f"{{{NS['m']}}}t"))
                else:
                    text = v.text if v is not None and v.text is not None else ""
                if text != "":
                    values[(r, col_index(cell.get("r")))] = text
        return values, heights, widths, default_h, default_w

    def images(self, part, heights, widths, default_h, default_w):
        """[(row, col, bytes, name)] for images anchored on the sheet, by their centre."""
        found = []
        for target in self.rels(part).values():
            if "/drawings/" not in target or not target.endswith(".xml"):
                continue
            drawing = self.xml(target)
            media = self.rels(target)
            if drawing is None:
                continue
            for anchor in list(drawing):
                start = anchor.find("xdr:from", NS)
                blip = anchor.find(".//a:blip", NS)
                ext = anchor.find("xdr:ext", NS)
                end = anchor.find("xdr:to", NS)
                if start is None or blip is None or blip.get(R_EMBED) not in media:
                    continue
                col0 = int(start.find("xdr:col", NS).text)
                row0 = int(start.find("xdr:row", NS).text)
                col_off = int(start.find("xdr:colOff", NS).text)
                row_off = int(start.find("xdr:rowOff", NS).text)
                if ext is not None:
                    cx, cy = int(ext.get("cx")), int(ext.get("cy"))
                elif end is not None:  # twoCellAnchor: use the top-left cell
                    cx = cy = 0
                else:
                    continue
                # walk rows (points) and columns (pixels) to the image centre
                y = row_off / EMU_PER_POINT + cy / EMU_PER_POINT / 2
                row = row0 + 1
                while y > heights.get(row, default_h) and row < row0 + 500:
                    y -= heights.get(row, default_h)
                    row += 1
                x = (col_off + cx / 2) / EMU_PER_PIXEL
                col = col0 + 1
                while x > widths.get(col, default_w) * 7 + 5 and col < col0 + 50:
                    x -= widths.get(col, default_w) * 7 + 5
                    col += 1
                path = media[blip.get(R_EMBED)]
                found.append((row, col, self.zip.read(path), posixpath.basename(path)))
        return found


def parse_attendance_sheet(fileobj) -> list[SheetRow]:
    book = Workbook(fileobj)
    part = book.sheet_part(SHEET_NAME)
    values, heights, widths, default_h, default_w = book.cells(part)

    header_row, columns = None, {}
    for (r, c), text in sorted(values.items()):
        if normalize(text) == "фио сотрудника" or normalize(text).startswith("фио"):
            header_row = r
            break
    if header_row is None:
        raise SheetImportError("Не нашёл строку заголовков с колонкой «ФИО сотрудника».")
    for (r, c), text in values.items():
        if r != header_row:
            continue
        label = normalize(text)
        for prefix, key in HEADERS.items():
            if label.startswith(prefix) and key not in columns:
                columns[key] = c
    missing = {"date", "name", "status"} - columns.keys()
    if missing:
        raise SheetImportError("В таблице нет колонок: дата, ФИО или статус.")

    def get(r, key):
        c = columns.get(key)
        return values.get((r, c), "").strip() if c else ""

    rows: dict[int, SheetRow] = {}
    last_row = max((r for r, _ in values), default=header_row)
    for r in range(header_row + 1, last_row + 1):
        name = get(r, "name")
        raw_date = get(r, "date")
        if not name or not raw_date:
            continue
        day = excel_date(raw_date)
        problems = []
        if day is None:
            continue
        raw_status = normalize(get(r, "status"))
        status = STATUS_BY_LABEL.get(raw_status)
        if raw_status and status is None:
            problems.append(f"неизвестный статус «{get(r, 'status')}»")
        check_in = excel_time(get(r, "check_in"))
        check_out = excel_time(get(r, "check_out"))
        if get(r, "check_in") and check_in is None:
            problems.append(f"не понял время прихода «{get(r, 'check_in')}»")
        if get(r, "check_out") and check_out is None:
            problems.append(f"не понял время ухода «{get(r, 'check_out')}»")
        comment_parts = [get(r, "comment")]
        # text typed into a photo column instead of a picture
        for key in ("photo", "photo_out"):
            text = get(r, key)
            if text and not text.lower().startswith("http"):
                comment_parts.append(text)
        rows[r] = SheetRow(
            row=r,
            date=day,
            name=re.sub(r"\s+", " ", name).strip(),
            status=status,
            check_in=check_in,
            check_out=check_out,
            confirmed=normalize(get(r, "confirmed")).startswith("подтвержд"),
            comment="\n".join(p for p in comment_parts if p),
            summary=get(r, "summary"),
            problems=problems,
        )

    photo_cols = {columns[k] for k in ("photo", "photo_out") if k in columns}
    for row, col, data, name in book.images(part, heights, widths, default_h, default_w):
        target = rows.get(row)
        if target is None or (photo_cols and col not in photo_cols):
            continue
        # prefer the check-in column if a row has two pictures
        if target.photo is None or col == columns.get("photo"):
            target.photo, target.photo_name = data, name

    return [rows[r] for r in sorted(rows)]


# --------------------------------------------------------------------------
# Planning and applying the import
# --------------------------------------------------------------------------

def _user_keys(user):
    first, last = (user.first_name or "").strip(), (user.last_name or "").strip()
    keys = {f"{first} {last}", f"{last} {first}", first, last, user.username or ""}
    if user.email:
        keys.add(user.email.split("@")[0])
    return {normalize(k) for k in keys if k and k.strip()}


def candidate_users():
    """People who can own attendance records: active employees and staff."""
    from django.contrib.auth import get_user_model
    from django.db.models import Q

    from core.enums import UserRole

    return list(
        get_user_model()
        .objects.filter(is_active=True)
        .filter(Q(role=UserRole.EMPLOYEE) | Q(is_staff=True) | Q(is_superuser=True))
        .order_by("first_name", "last_name", "username")
    )


def guess_user(name, users):
    """The one user whose name, first name, last name or login matches; else None."""
    key = normalize(name)
    matches = [u for u in users if key in _user_keys(u)]
    if len(matches) == 1:
        return matches[0]
    # "Бахредин Зургамбаев" vs a user who has only the first name filled in
    first_word = key.split(" ")[0]
    matches = [u for u in users if first_word in _user_keys(u)]
    return matches[0] if len(matches) == 1 else None


def _photo_file(row):
    from django.core.files.base import ContentFile

    if not row.photo:
        return None
    from django.conf import settings

    if len(row.photo) > settings.ATTENDANCE_MAX_IMAGE_BYTES:
        return None
    if row.photo.startswith(b"\xff\xd8\xff"):
        ext = ".jpg"
    elif row.photo.startswith(b"\x89PNG\r\n\x1a\n"):
        ext = ".png"
    else:
        return None
    return ContentFile(row.photo, name=f"sheet{ext}")


def plan_import(rows, mapping, users):
    """Decide per row what will happen. `mapping` is {sheet name: user id or None}."""
    from src.attendance.models import AttendanceRecord

    by_id = {u.id: u for u in users}
    people = {}
    for row in rows:
        if row.name in people:
            continue
        if row.name in mapping:
            user = by_id.get(mapping[row.name]) if mapping[row.name] else None
        else:
            user = guess_user(row.name, users)
        people[row.name] = user

    wanted = {(people[r.name].id, r.date) for r in rows if people[r.name]}
    existing = set(
        AttendanceRecord.objects.filter(
            user_id__in={u for u, _ in wanted}, date__in={d for _, d in wanted}
        ).values_list("user_id", "date")
    )

    plan = []
    seen = set()
    for row in rows:
        user = people[row.name]
        status = row.status
        if status is None and row.check_in:
            status = AttendanceRecord.Status.PRESENT
        if status is None:
            action = "skip_empty"
        elif user is None:
            action = "skip_no_user"
        elif (user.id, row.date) in existing or (user.id, row.date) in seen:
            action = "exists"
        else:
            action = "create"
            seen.add((user.id, row.date))
        plan.append((row, user, status, action))
    return people, plan


def apply_import(plan, importer):
    """Create the planned records. Returns how many were created."""
    from django.db import transaction
    from django.utils import timezone

    from src.attendance.models import AttendanceRecord
    from src.attendance.services import local_datetime

    created = 0
    with transaction.atomic():
        for row, user, status, action in plan:
            if action != "create":
                continue
            check_in_at = check_out_at = None
            if status not in AttendanceRecord.ABSENCE_STATUSES and row.check_in:
                check_in_at = local_datetime(row.date, row.check_in)
                if row.check_out:
                    check_out_at = local_datetime(row.date, row.check_out)
                    if check_out_at <= check_in_at:  # left after midnight
                        check_out_at += timedelta(days=1)
            record = AttendanceRecord(
                user=user,
                date=row.date,
                status=status,
                check_in_at=check_in_at,
                check_out_at=check_out_at,
                work_summary=row.summary,
                comment=row.comment,
            )
            if row.confirmed:
                record.confirmed_by = importer
                record.confirmed_at = timezone.now()
            photo = _photo_file(row) if check_in_at else None
            if photo is not None:
                record.check_in_photo = photo
            record.save()
            created += 1
    return created
