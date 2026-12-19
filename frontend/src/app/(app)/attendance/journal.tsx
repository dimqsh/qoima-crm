"use client";

import { useMemo, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { CircleCheck, Clock3, Pencil, ShieldCheck, Trash2 } from "lucide-react";
import { Avatar } from "@/components/ui/avatar";
import { Badge } from "@/components/ui/badge";
import { Table, THead, TR, TH, TD } from "@/components/ui/table";
import { asApiError } from "@/lib/api";
import { attendance } from "@/lib/endpoints";
import {
  ATTENDANCE_STATUS_META,
  formatAttendanceTime,
  formatHours,
  formatWorkday,
  formatWorkdayLong,
  companyToday,
} from "@/lib/attendance-meta";
import type { AttendanceRecord } from "@/lib/types";
import { cn, plural } from "@/lib/utils";
import { CaptureThumb } from "./capture-thumb";
import { RecordEditDialog, invalidateAttendance } from "./record-dialogs";

const COLUMNS = 8;

/** Journal of the whole team as a table, with a divider row per workday. */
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
        (a.check_in_at ?? "~").localeCompare(b.check_in_at ?? "~"),
      ),
    }));
  }, [records]);

  return (
    <Table className="min-w-[900px]">
      <THead>
        <TR className="hover:bg-transparent">
          <TH className="px-3 sm:px-3 font-semibold text-ink-2">Сотрудник</TH>
          <TH className="px-3 sm:px-3 font-semibold text-ink-2">Статус</TH>
          <TH className="px-3 sm:px-3 font-semibold text-ink-2 text-right">Приход</TH>
          <TH className="px-3 sm:px-3 font-semibold text-ink-2 text-right">Уход</TH>
          <TH className="px-3 sm:px-3 font-semibold text-ink-2 text-right">Часы</TH>
          <TH className="px-3 sm:px-3 font-semibold text-ink-2">Фото · экран</TH>
          <TH className="px-3 sm:px-3 font-semibold text-ink-2 w-full">Что сделано</TH>
          <TH className="px-3 sm:px-3 font-semibold text-ink-2 text-right">Проверка</TH>
        </TR>
      </THead>
      <tbody>
        {days.map((day) => (
          <DayRows
            key={day.date}
            date={day.date}
            records={day.records}
            canManage={canManage}
            currentUserId={currentUserId}
          />
        ))}
        {!loading && records.length === 0 && (
          <TR className="hover:bg-transparent">
            <TD colSpan={COLUMNS} className="text-center text-ink-4 py-12">
              За выбранный период отметок нет.
            </TD>
          </TR>
        )}
      </tbody>
    </Table>
  );
}

function DayRows({
  date,
  records,
  canManage,
  currentUserId,
}: {
  date: string;
  records: AttendanceRecord[];
  canManage: boolean;
  currentUserId: number | null;
}) {
  const came = records.filter((r) => r.check_in_at).length;
  const late = records.filter((r) => r.status === "late").length;
  const hours = records.reduce((sum, r) => sum + (r.worked_hours ?? 0), 0);
  const isToday = date === companyToday();
  return (
    <>
      <tr>
        <td
          colSpan={COLUMNS}
          className={cn(
            "h-8 px-3 border-b border-hairline",
            isToday ? "bg-accent-soft" : "bg-surface"
          )}
        >
          <div className="flex items-baseline justify-between gap-3">
            <span className="text-[13px] font-semibold text-ink first-letter:uppercase">
              {isToday ? `Сегодня, ${formatWorkdayLong(date)}` : formatWorkdayLong(date)}
            </span>
            <span className="text-[12px] text-ink-3 tabular-nums">
              {came > 0
                ? `${came} ${plural(came, "пришёл", "пришли", "пришли")}`
                : "никто не работал"}
              {late > 0 &&
                ` · ${late} ${plural(late, "опоздание", "опоздания", "опозданий")}`}
              {hours > 0 && ` · ${formatHours(Math.round(hours * 10) / 10)}`}
            </span>
          </div>
        </td>
      </tr>
      {records.map((r) => (
        <RecordRow
          key={r.id}
          r={r}
          canManage={canManage}
          isOwn={r.user === currentUserId}
        />
      ))}
    </>
  );
}

function RecordRow({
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
  // older records were closed before check-out captures existed
  const hasOut = r.has_out_photo || r.has_out_screenshot;
  const report = r.work_summary || r.comment;
  const worked = Boolean(r.check_in_at);

  return (
    <TR
      className={cn(
        "[&>td]:py-2 [&>td]:px-3 sm:[&>td]:px-3 [&>td]:align-top [&>td]:h-auto",
        isOwn && "bg-accent-soft/30"
      )}
    >
      <TD className="whitespace-nowrap">
        <span className="flex items-center gap-2 h-9">
          <Avatar name={r.user_name} size={24} />
          <span className="max-w-[140px] truncate font-medium">{r.user_name}</span>
          {isOwn && <span className="text-[11px] text-ink-3">(вы)</span>}
        </span>
      </TD>
      <TD className="whitespace-nowrap">
        <span className="flex items-center h-9">
          <Badge tone={meta.tone}>{meta.label}</Badge>
        </span>
      </TD>
      <TD className="text-right tabular-nums whitespace-nowrap leading-9">
        {formatAttendanceTime(r.check_in_at)}
      </TD>
      <TD className="text-right tabular-nums whitespace-nowrap leading-9">
        {r.is_open ? (
          <span className="text-tag-green-fg text-[12px]">на работе</span>
        ) : (
          formatAttendanceTime(r.check_out_at)
        )}
      </TD>
      <TD className="text-right tabular-nums whitespace-nowrap leading-9 text-ink-2">
        {r.worked_hours !== null ? formatHours(r.worked_hours) : "—"}
      </TD>
      <TD>
        {worked ? (
          <div className="flex flex-col gap-1">
            <CapturePair label={hasOut ? "приход" : undefined}>
              <CaptureThumb recordId={r.id} kind="photo" available={r.has_photo} caption={caption} />
              <CaptureThumb recordId={r.id} kind="screenshot" available={r.has_screenshot} caption={caption} />
            </CapturePair>
            {hasOut && (
              <CapturePair label="уход">
                <CaptureThumb recordId={r.id} kind="out-photo" available={r.has_out_photo} caption={caption} />
                <CaptureThumb
                  recordId={r.id}
                  kind="out-screenshot"
                  available={r.has_out_screenshot}
                  caption={caption}
                />
              </CapturePair>
            )}
          </div>
        ) : (
          <span className="text-ink-4 leading-9">—</span>
        )}
      </TD>
      <TD className="min-w-[200px]">
        <div className="min-h-9 flex items-center">
          {report ? (
            <ExpandableText text={report} lines={2} />
          ) : (
            <span className="text-[13px] text-ink-4">{r.is_open ? "после ухода" : "—"}</span>
          )}
        </div>
      </TD>
      <RecordActions r={r} canManage={canManage} isOwn={isOwn} />
    </TR>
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
    "h-8 w-8 grid place-items-center rounded-md border border-hairline-strong bg-canvas text-ink-2 shadow-sm hover:text-ink hover:bg-surface-2 hover:border-ink-4 transition-colors [&_svg]:stroke-[2.25]";
  const confirmedTitle = `Подтвердил: ${r.confirmed_by_name}`;

  return (
    <TD className="px-2 sm:px-2">
      <div className="flex items-center justify-end gap-1">
        {canManage ? (
          <button
            type="button"
            onClick={() => confirm.mutate()}
            disabled={confirm.isPending}
            title={r.confirmed ? `${confirmedTitle}. Нажмите, чтобы снять.` : "Подтвердить отметку"}
            className={cn(
              "inline-flex items-center gap-1.5 h-8 px-2.5 rounded-md border text-[12px] font-semibold whitespace-nowrap shadow-sm transition-colors [&_svg]:stroke-[2.25]",
              r.confirmed
                ? "bg-tag-green-bg border-tag-green-fg/30 text-tag-green-fg hover:opacity-80"
                : "bg-canvas border-hairline-strong text-ink hover:bg-surface-2 hover:border-ink-4"
            )}
          >
            {r.confirmed ? <CircleCheck className="h-4 w-4" /> : <ShieldCheck className="h-4 w-4" />}
            {r.confirmed ? "Подтверждено" : "Подтвердить"}
          </button>
        ) : (
          <span
            title={r.confirmed ? confirmedTitle : "Руководитель ещё не проверил"}
            className={cn(
              "inline-flex items-center gap-1.5 h-8 px-2.5 rounded-md text-[12px] font-semibold whitespace-nowrap [&_svg]:stroke-[2.25]",
              r.confirmed ? "bg-tag-green-bg text-tag-green-fg" : "bg-surface-2 text-ink-3"
            )}
          >
            {r.confirmed ? <CircleCheck className="h-4 w-4" /> : <Clock3 className="h-4 w-4" />}
            {r.confirmed ? "Подтверждено" : "Не проверено"}
          </span>
        )}
        {canEdit && (
          <RecordEditDialog
            record={r}
            asManager={canManage}
            trigger={
              <button type="button" title={canManage ? "Исправить" : "Изменить отчёт"} className={iconButton}>
                <Pencil className="h-4 w-4" />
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
            <Trash2 className="h-4 w-4" />
          </button>
        )}
      </div>
    </TD>
  );
}

/** Long reports stay readable: clamped, with a toggle to show everything. */
export function ExpandableText({
  text,
  lines = 3,
}: {
  text: string;
  lines?: 2 | 3;
}) {
  const [open, setOpen] = useState(false);
  const long = text.length > 140 || text.split("\n").length > lines;
  return (
    <div className="text-[13px] text-ink-2 leading-relaxed">
      <p
        className={cn(
          "whitespace-pre-line break-words",
          !open && long && (lines === 2 ? "line-clamp-2" : "line-clamp-3"),
        )}
      >
        {text}
      </p>
      {long && (
        <button
          type="button"
          onClick={() => setOpen(!open)}
          className="mt-0.5 text-[12px] font-semibold text-accent hover:underline"
        >
          {open ? "свернуть" : "ещё"}
        </button>
      )}
    </div>
  );
}

function CapturePair({ label, children }: { label?: string; children: React.ReactNode }) {
  return (
    <span className="flex items-center gap-1">
      {children}
      {label && <span className="pl-1 text-[11px] font-medium text-ink-4">{label}</span>}
    </span>
  );
}
