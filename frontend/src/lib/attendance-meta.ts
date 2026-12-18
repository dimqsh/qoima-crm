import type { AttendanceAbsenceStatus, AttendanceStatus } from "./types";

/** Company time zone; the backend computes workdays and lateness in it too. */
export const ATTENDANCE_TZ = "Asia/Almaty";
/** Asia/Almaty is a fixed UTC+5 (no DST since 2024). */
const ATTENDANCE_UTC_OFFSET = "+05:00";

type Tone = "green" | "yellow" | "blue" | "red" | "orange" | "purple";

export const ATTENDANCE_STATUS_META: Record<
  AttendanceStatus,
  { label: string; tone: Tone }
> = {
  present: { label: "Присутствует", tone: "green" },
  late: { label: "Опоздал", tone: "yellow" },
  remote: { label: "Удалённо", tone: "blue" },
  absent: { label: "Отсутствует", tone: "red" },
  sick: { label: "Больничный", tone: "orange" },
  vacation: { label: "Отпуск", tone: "purple" },
};

export const ATTENDANCE_STATUSES = Object.keys(
  ATTENDANCE_STATUS_META
) as AttendanceStatus[];

export const ABSENCE_OPTIONS: { value: AttendanceAbsenceStatus; label: string }[] = [
  { value: "sick", label: "Больничный" },
  { value: "vacation", label: "Отпуск" },
  { value: "absent", label: "Не выйду (другая причина)" },
];

const timeFmt = new Intl.DateTimeFormat("ru-RU", {
  hour: "2-digit",
  minute: "2-digit",
  timeZone: ATTENDANCE_TZ,
});

const dayFmt = new Intl.DateTimeFormat("ru-RU", {
  weekday: "short",
  day: "numeric",
  month: "short",
  timeZone: "UTC",
});

const dayLongFmt = new Intl.DateTimeFormat("ru-RU", {
  weekday: "long",
  day: "numeric",
  month: "long",
  timeZone: "UTC",
});

/** "пятница, 18 декабря" for a YYYY-MM-DD workday. */
export function formatWorkdayLong(date: string): string {
  const d = new Date(`${date}T00:00:00Z`);
  return Number.isNaN(d.getTime()) ? date : dayLongFmt.format(d);
}

/** "09:45" in company time, or "—". */
export function formatAttendanceTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? "—" : timeFmt.format(d);
}

/** "чт, 18 дек." for a YYYY-MM-DD workday. */
export function formatWorkday(date: string): string {
  const d = new Date(`${date}T00:00:00Z`);
  return Number.isNaN(d.getTime()) ? date : dayFmt.format(d);
}

export function formatHours(hours: number | null | undefined): string {
  if (hours === null || hours === undefined) return "—";
  return `${hours.toLocaleString("ru-RU", { maximumFractionDigits: 1 })} ч`;
}

/** HH:MM in company time, for <input type="time">. */
export function toTimeInput(iso: string | null | undefined): string {
  return iso ? formatAttendanceTime(iso) : "";
}

/**
 * Builds an ISO timestamp from a workday and a company-time HH:MM.
 * `after` lets a check-out earlier than the check-in roll over to the next day
 * (a shift that ended after midnight).
 */
export function fromTimeInput(
  date: string,
  time: string,
  after?: string | null
): string | null {
  if (!time) return null;
  let value = new Date(`${date}T${time}:00${ATTENDANCE_UTC_OFFSET}`);
  if (after && value <= new Date(after)) {
    value = new Date(value.getTime() + 24 * 60 * 60 * 1000);
  }
  return value.toISOString();
}

/** YYYY-MM-DD of "today" in company time. */
export function companyToday(): string {
  return new Intl.DateTimeFormat("en-CA", { timeZone: ATTENDANCE_TZ }).format(
    new Date()
  );
}

export function firstDayOfMonth(date: string): string {
  return `${date.slice(0, 8)}01`;
}
