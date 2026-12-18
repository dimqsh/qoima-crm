"use client";

import { useMemo, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { CircleCheck, Pencil, ShieldCheck, Trash2 } from "lucide-react";
import { Avatar } from "@/components/ui/avatar";
import { Badge } from "@/components/ui/badge";
import { asApiError } from "@/lib/api";
import { attendance } from "@/lib/endpoints";
import {
  ATTENDANCE_STATUS_META,
  formatAttendanceTime,
  formatHours,
  formatWorkday,
  formatWorkdayLong,
} from "@/lib/attendance-meta";
import type { AttendanceRecord } from "@/lib/types";
import { cn, plural } from "@/lib/utils";
import { CaptureThumb } from "./capture-thumb";
import { RecordEditDialog, invalidateAttendance } from "./record-dialogs";

/** Journal of the whole team, grouped by workday (newest first). */
export function Journal({
  records,
  canManage,
  currentUserId,
  loading,
}: {
  records: AttendanceRecord[];
  canManage: boolean;
  currentUserId: number | null;
  loading: boolean;
}) {
  const days = useMemo(() => {
    const byDate = new Map<string, AttendanceRecord[]>();
    for (const r of records) {
      const list = byDate.get(r.date) ?? [];
      list.push(r);
      byDate.set(r.date, list);
    }
    return [...byDate.entries()].map(([date, list]) => ({
      date,
      records: list.sort((a, b) =>
        (a.check_in_at ?? "~").localeCompare(b.check_in_at ?? "~")
      ),
    }));
  }, [records]);

  if (!loading && records.length === 0) {
    return (
      <p className="px-5 py-12 text-center text-[13px] text-ink-4">
        За выбранный период отметок нет.
      </p>
    );
  }

  return (
    <div>
      {days.map((day) => (
        <section key={day.date}>
          <DayHeader date={day.date} records={day.records} />
          <ul>
            {day.records.map((r) => (
              <RecordItem
                key={r.id}
                r={r}
                canManage={canManage}
                isOwn={r.user === currentUserId}
              />
            ))}
          </ul>
        </section>
      ))}
    </div>
  );
}

function DayHeader({ date, records }: { date: string; records: AttendanceRecord[] }) {
  const came = records.filter((r) => r.check_in_at).length;
  const late = records.filter((r) => r.status === "late").length;
  const hours = records.reduce((sum, r) => sum + (r.worked_hours ?? 0), 0);
  return (
    <div className="sticky top-0 z-[1] flex flex-wrap items-baseline justify-between gap-2 px-5 py-2.5 bg-surface border-y border-hairline">
      <h3 className="text-[13px] font-medium text-ink first-letter:uppercase">
        {formatWorkdayLong(date)}
      </h3>
      <span className="text-[12px] text-ink-3 tabular-nums">
        {came} {plural(came, "пришёл", "пришли", "пришли")}
        {late > 0 && ` · ${late} ${plural(late, "опоздание", "опоздания", "опозданий")}`}
        {hours > 0 && ` · ${formatHours(Math.round(hours * 10) / 10)}`}
      </span>
    </div>
  );
}

function RecordItem({
  r,
  canManage,
  isOwn,
}: {
  r: AttendanceRecord;
  canManage: boolean;
  isOwn: boolean;
}) {
  const meta = ATTENDANCE_STATUS_META[r.status];
  const caption = `${r.user_name} · ${formatWorkday(r.date)}`;
  const report = r.work_summary || r.comment;

  return (
    <li
      className={cn(
        "px-5 py-4 border-b border-hairline last:border-b-0",
        isOwn && "bg-accent-soft/40"
      )}
    >
      <div className="flex flex-wrap items-center gap-x-5 gap-y-3">
        {/* Who */}
        <div className="flex items-center gap-3 min-w-0 w-full sm:w-[200px]">
          <Avatar name={r.user_name} size={34} />
          <div className="min-w-0">
            <div className="text-[14px] font-medium text-ink truncate">
              {r.user_name}
              {isOwn && <span className="ml-1.5 text-[11px] font-normal text-ink-3">(вы)</span>}
            </div>
            <Badge tone={meta.tone} className="mt-1">
              {meta.label}
            </Badge>
          </div>
        </div>

        {/* When */}
        <div className="text-[13px] tabular-nums w-[118px]">
          {r.check_in_at ? (
            <>
              <div className="text-ink whitespace-nowrap">
                {formatAttendanceTime(r.check_in_at)}
                <span className="text-ink-4"> → </span>
                {r.is_open ? (
                  <span className="text-tag-green-fg">на работе</span>
                ) : (
                  formatAttendanceTime(r.check_out_at)
                )}
              </div>
              <div className="text-ink-3 mt-0.5">
                {r.worked_hours !== null ? formatHours(r.worked_hours) : "смена идёт"}
              </div>
            </>
          ) : (
            <span className="text-ink-4">не работал</span>
          )}
        </div>

        {/* Proof */}
        {r.check_in_at && (
          <div className="flex gap-1.5">
            <CaptureThumb recordId={r.id} kind="photo" available={r.has_photo} caption={caption} size="md" />
            <CaptureThumb recordId={r.id} kind="screenshot" available={r.has_screenshot} caption={caption} size="md" />
          </div>
        )}

        {/* Review + actions */}
        <div className="flex items-center gap-1 ml-auto">
          <RecordActions r={r} canManage={canManage} isOwn={isOwn} />
        </div>
      </div>

      {/* What was done */}
      <div className="mt-3 sm:pl-[46px]">
        {report ? (
          <ExpandableText text={report} lines={3} />
        ) : (
          <span className="text-[13px] text-ink-4">
            {r.is_open ? "Отчёт появится после ухода" : "Без отчёта"}
          </span>
        )}
      </div>
    </li>
  );
}

function RecordActions({
  r,
  canManage,
  isOwn,
}: {
  r: AttendanceRecord;
  canManage: boolean;
  isOwn: boolean;
}) {
  const qc = useQueryClient();
  const confirm = useMutation({
    mutationFn: () => attendance.confirm(r.id, !r.confirmed),
    onSuccess: (saved) => {
      invalidateAttendance(qc);
      toast.success(saved.confirmed ? "Подтверждено." : "Подтверждение снято.");
    },
    onError: (err) => toast.error(asApiError(err).message),
  });
  const remove = useMutation({
    mutationFn: () => attendance.remove(r.id),
    onSuccess: () => {
      invalidateAttendance(qc);
      toast.success("Отметка удалена.");
    },
    onError: (err) => toast.error(asApiError(err).message),
  });

  const canEdit = canManage || (isOwn && !r.confirmed);
  const iconButton =
    "h-7 w-7 grid place-items-center rounded text-ink-3 hover:text-ink hover:bg-surface-2 transition-colors";

  return (
    <>
      {canManage ? (
        <button
          type="button"
          onClick={() => confirm.mutate()}
          disabled={confirm.isPending}
          title={
            r.confirmed
              ? `Подтвердил: ${r.confirmed_by_name}. Нажмите, чтобы снять.`
              : "Подтвердить"
          }
          className={cn(
            "inline-flex items-center gap-1 h-7 px-2 rounded-md text-[12px] whitespace-nowrap transition-colors",
            r.confirmed
              ? "bg-tag-green-bg text-tag-green-fg hover:opacity-80"
              : "border border-hairline-strong text-ink-3 hover:text-ink hover:bg-surface-2"
          )}
        >
          {r.confirmed ? <CircleCheck className="h-3.5 w-3.5" /> : <ShieldCheck className="h-3.5 w-3.5" />}
          {r.confirmed ? "Подтверждено" : "Подтвердить"}
        </button>
      ) : r.confirmed ? (
        <span
          title={`Подтвердил: ${r.confirmed_by_name}`}
          className="inline-flex items-center gap-1 h-7 px-2 rounded-md text-[12px] bg-tag-green-bg text-tag-green-fg whitespace-nowrap"
        >
          <CircleCheck className="h-3.5 w-3.5" />
          Подтверждено
        </span>
      ) : (
        <span className="inline-flex items-center h-7 px-2 text-[12px] text-ink-4 whitespace-nowrap">
          не проверено
        </span>
      )}
      {canEdit && (
        <RecordEditDialog
          record={r}
          asManager={canManage}
          trigger={
            <button type="button" title={canManage ? "Исправить" : "Изменить отчёт"} className={iconButton}>
              <Pencil className="h-3.5 w-3.5" />
            </button>
          }
        />
      )}
      {canManage && (
        <button
          type="button"
          title="Удалить"
          disabled={remove.isPending}
          onClick={() => {
            if (
              window.confirm(
                `Удалить отметку «${r.user_name}» за ${formatWorkday(r.date)}? Фото и снимок экрана тоже удалятся.`
              )
            ) {
              remove.mutate();
            }
          }}
          className={cn(iconButton, "hover:text-danger hover:bg-tag-red-bg/30")}
        >
          <Trash2 className="h-3.5 w-3.5" />
        </button>
      )}
    </>
  );
}

/** Long reports stay readable: clamped, with a toggle to show everything. */
export function ExpandableText({ text, lines = 3 }: { text: string; lines?: 2 | 3 }) {
  const [open, setOpen] = useState(false);
  const long = text.length > 140 || text.split("\n").length > lines;
  return (
    <div className="text-[13px] text-ink-2 leading-relaxed">
      <p
        className={cn(
          "whitespace-pre-line break-words",
          !open && long && (lines === 2 ? "line-clamp-2" : "line-clamp-3")
        )}
      >
        {text}
      </p>
      {long && (
        <button
          type="button"
          onClick={() => setOpen(!open)}
          className="mt-0.5 text-[12px] text-accent hover:underline"
        >
          {open ? "свернуть" : "ещё"}
        </button>
      )}
    </div>
  );
}
