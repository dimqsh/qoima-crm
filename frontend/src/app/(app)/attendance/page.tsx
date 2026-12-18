"use client";

import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import {
  AlertTriangle,
  CircleCheck,
  Clock,
  LogIn,
  LogOut,
  Pencil,
  ShieldCheck,
  Thermometer,
  Trash2,
  X,
} from "lucide-react";
import { Topbar } from "@/components/app-shell/topbar";
import { Panel, PanelHeader, PanelTitle, PanelBody } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Table, THead, TR, TH, TD } from "@/components/ui/table";
import { LoadMore } from "@/components/load-more";
import { PermissionDenied } from "@/components/permission-gate";
import { asApiError } from "@/lib/api";
import { attendance, employees } from "@/lib/endpoints";
import { useRole } from "@/lib/permissions";
import { usePagedList } from "@/lib/use-paged-list";
import { userDisplayName, userIdOf } from "@/lib/user-helpers";
import { cn, plural } from "@/lib/utils";
import {
  ATTENDANCE_STATUSES,
  ATTENDANCE_STATUS_META,
  companyToday,
  firstDayOfMonth,
  formatAttendanceTime,
  formatHours,
  formatWorkday,
} from "@/lib/attendance-meta";
import type {
  AttendanceFilters,
  AttendanceRecord,
  AttendanceStatus,
  AttendanceSummary,
  AttendanceToday,
} from "@/lib/types";
import { CaptureThumb } from "./capture-thumb";
import { CheckInDialog } from "./check-in-dialog";
import {
  AbsenceDialog,
  CheckOutDialog,
  RecordEditDialog,
  invalidateAttendance,
} from "./record-dialogs";

const SELECT_CLASS =
  "h-8 w-full md:w-[190px] bg-canvas border border-hairline-strong rounded-md px-2.5 text-[13px] text-ink hover:border-ink-5 focus:border-accent outline-none transition-all cursor-pointer";

export default function AttendancePage() {
  const role = useRole();
  const allowed = role === "employee";

  const today = companyToday();
  const [fromDate, setFromDate] = useState(firstDayOfMonth(today));
  const [toDate, setToDate] = useState(today);
  const [userFilter, setUserFilter] = useState<number | null>(null);
  const [statusFilter, setStatusFilter] = useState<AttendanceStatus | null>(null);

  const todayQ = useQuery({
    queryKey: ["attendance-today"],
    queryFn: attendance.today,
    enabled: allowed,
    refetchInterval: 60_000,
  });
  const canManage = Boolean(todayQ.data?.can_manage);

  const filters: AttendanceFilters = useMemo(
    () => ({
      from_date: fromDate || undefined,
      to_date: toDate || undefined,
      user: userFilter ?? undefined,
      status: statusFilter ?? undefined,
    }),
    [fromDate, toDate, userFilter, statusFilter]
  );

  const paged = usePagedList({
    queryKey: ["attendance", "paged", filters],
    fetchPage: (page) => attendance.page(filters, page),
    enabled: allowed,
  });
  const summaryQ = useQuery({
    queryKey: ["attendance-summary", filters],
    queryFn: () => attendance.summary(filters),
    enabled: allowed,
  });
  const employeesQ = useQuery({
    queryKey: ["employees"],
    queryFn: employees.list,
    enabled: allowed && canManage,
  });

  const people = useMemo(
    () =>
      (employeesQ.data ?? [])
        .map((e) => ({ id: userIdOf(e.user), name: userDisplayName(e.user) }))
        .filter((p): p is { id: number; name: string } => p.id !== null)
        .sort((a, b) => a.name.localeCompare(b.name, "ru")),
    [employeesQ.data]
  );

  const filtersActive =
    fromDate !== firstDayOfMonth(today) ||
    toDate !== today ||
    userFilter !== null ||
    statusFilter !== null;

  if (!allowed) {
    return (
      <>
        <Topbar eyebrow="Команда" title="Отметки" />
        <PermissionDenied
          title="Отметки доступны только сотрудникам"
          detail="Эта страница для учёта рабочего времени сотрудников Qoima."
        />
      </>
    );
  }

  return (
    <>
      <Topbar eyebrow="Команда" title="Отметки" />
      <main className="flex-1 px-4 sm:px-6 lg:px-10 py-6 sm:py-10 max-w-[1280px] mx-auto w-full">
        <header className="mb-6 anim-rise">
          <h1 className="font-display text-[28px] tracking-tight text-ink">Отметки</h1>
          <p className="mt-2 text-[14px] text-ink-3">
            Приход с фото и снимком экрана, уход с отчётом за день.
            {canManage && " Вы видите отметки всей команды и можете их подтверждать."}
          </p>
        </header>

        <TodayCard query={todayQ} />

        <section className="grid grid-cols-2 md:grid-cols-4 xl:grid-cols-8 gap-3 my-6 stagger">
          <SummaryStats summary={summaryQ.data} />
        </section>

        {canManage && summaryQ.data && summaryQ.data.by_user.length > 0 && (
          <ByUserPanel
            summary={summaryQ.data}
            active={userFilter}
            onSelect={(id) => setUserFilter(id === userFilter ? null : id)}
          />
        )}

        <section className="flex flex-col md:flex-row md:flex-wrap md:items-end gap-3 mb-4 anim-fade">
          <FilterField label="С даты">
            <Input
              type="date"
              value={fromDate}
              onChange={(e) => setFromDate(e.target.value)}
              className="w-full md:w-[160px]"
            />
          </FilterField>
          <FilterField label="По дату">
            <Input
              type="date"
              value={toDate}
              onChange={(e) => setToDate(e.target.value)}
              className="w-full md:w-[160px]"
            />
          </FilterField>
          {canManage && (
            <FilterField label="Сотрудник">
              <select
                value={userFilter ?? ""}
                onChange={(e) => setUserFilter(e.target.value ? Number(e.target.value) : null)}
                className={SELECT_CLASS}
              >
                <option value="">Все сотрудники</option>
                {people.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </select>
            </FilterField>
          )}
          <FilterField label="Статус">
            <select
              value={statusFilter ?? ""}
              onChange={(e) =>
                setStatusFilter((e.target.value || null) as AttendanceStatus | null)
              }
              className={SELECT_CLASS}
            >
              <option value="">Все статусы</option>
              {ATTENDANCE_STATUSES.map((s) => (
                <option key={s} value={s}>
                  {ATTENDANCE_STATUS_META[s].label}
                </option>
              ))}
            </select>
          </FilterField>
          {filtersActive && (
            <Button
              variant="outline"
              size="md"
              onClick={() => {
                setFromDate(firstDayOfMonth(today));
                setToDate(today);
                setUserFilter(null);
                setStatusFilter(null);
              }}
            >
              <X className="h-3.5 w-3.5" />
              Сбросить
            </Button>
          )}
        </section>

        {paged.query.isError && (
          <Panel className="p-6 mb-6 anim-fade">
            <div className="flex items-start gap-4">
              <div className="h-10 w-10 grid place-items-center bg-tag-red-bg text-tag-red-fg rounded-md">
                <AlertTriangle className="h-4 w-4" />
              </div>
              <div>
                <h3 className="text-[14px] text-ink font-medium">
                  Не удалось загрузить отметки
                </h3>
                <p className="text-[13px] text-ink-3 mt-1">
                  {asApiError(paged.query.error).message}
                </p>
              </div>
            </div>
          </Panel>
        )}

        <Panel>
          <PanelHeader>
            <PanelTitle>Журнал</PanelTitle>
            <span className="text-[12px] text-ink-3">
              {paged.query.isLoading
                ? "Загрузка…"
                : `${paged.total} ${plural(paged.total, "отметка", "отметки", "отметок")}`}
            </span>
          </PanelHeader>
          <Table>
            <THead>
              <TR>
                <TH>Дата</TH>
                {canManage && <TH>Сотрудник</TH>}
                <TH>Статус</TH>
                <TH className="text-right">Приход</TH>
                <TH className="text-right">Уход</TH>
                <TH className="text-right hidden sm:table-cell">Часы</TH>
                <TH className="hidden md:table-cell">Фото / экран</TH>
                <TH className="hidden lg:table-cell">Что сделано</TH>
                <TH>Проверка</TH>
                <TH className="w-20"></TH>
              </TR>
            </THead>
            <tbody>
              {paged.items.map((r) => (
                <RecordRow key={r.id} r={r} canManage={canManage} />
              ))}
              {!paged.query.isLoading && paged.items.length === 0 && (
                <TR>
                  <TD colSpan={canManage ? 10 : 9} className="text-center text-ink-4 py-12">
                    За выбранный период отметок нет.
                  </TD>
                </TR>
              )}
            </tbody>
          </Table>
          <LoadMore
            shown={paged.items.length}
            total={paged.total}
            hasMore={paged.hasMore}
            onMore={paged.loadMore}
            onAll={paged.loadAll}
            loading={paged.isLoadingMore}
          />
        </Panel>
      </main>
    </>
  );
}

/* ------------------------------ Today ------------------------------ */

function TodayCard({
  query,
}: {
  query: { data?: AttendanceToday; isLoading: boolean; isError: boolean; error: unknown };
}) {
  const data = query.data;
  if (query.isLoading || !data) {
    return (
      <Panel className="p-5 text-[13px] text-ink-3">
        {query.isError ? asApiError(query.error).message : "Загрузка…"}
      </Panel>
    );
  }

  const record = data.record;
  const pending = data.pending_check_out;

  return (
    <div className="flex flex-col gap-3">
      {pending && (
        <Panel className="p-4 flex flex-col sm:flex-row sm:items-center gap-3 border-tag-yellow-bg">
          <AlertTriangle className="h-4 w-4 text-tag-yellow-fg shrink-0" />
          <p className="flex-1 text-[13px] text-ink-2">
            Вы не отметили уход за {formatWorkday(pending.date)} (пришли в{" "}
            {formatAttendanceTime(pending.check_in_at)}). Отметьте сейчас — время
            ухода поставится текущее, руководитель сможет поправить.
          </p>
          <CheckOutDialog
            record={pending}
            trigger={
              <Button variant="secondary" size="sm">
                <LogOut className="h-3.5 w-3.5" />
                Отметить уход
              </Button>
            }
          />
        </Panel>
      )}

      <Panel className="p-5 sm:p-6">
        <div className="flex flex-col lg:flex-row lg:items-center gap-5">
          <div className="flex items-start gap-4 flex-1 min-w-0">
            <div className="h-11 w-11 grid place-items-center rounded-lg bg-accent-soft text-accent-ink shrink-0">
              <Clock className="h-5 w-5" />
            </div>
            <div className="min-w-0">
              <div className="text-[12px] text-ink-3">
                Сегодня, {formatWorkday(data.date)}
              </div>
              <TodayHeadline record={record} lateAfter={data.late_after} />
            </div>
          </div>

          {record && record.has_photo && (
            <div className="flex gap-2">
              <CaptureThumb recordId={record.id} kind="photo" available size="lg" caption="Сегодня" />
              <CaptureThumb
                recordId={record.id}
                kind="screenshot"
                available={record.has_screenshot}
                size="lg"
                caption="Сегодня"
              />
            </div>
          )}

          <div className="flex flex-wrap gap-2">
            {!record && (
              <>
                <CheckInDialog
                  lateAfter={data.late_after}
                  trigger={
                    <Button variant="primary" size="lg">
                      <LogIn className="h-4 w-4" />
                      Отметить приход
                    </Button>
                  }
                />
                <AbsenceDialog
                  trigger={
                    <Button variant="secondary" size="lg">
                      <Thermometer className="h-4 w-4" />
                      Не выйду
                    </Button>
                  }
                />
              </>
            )}
            {record?.is_open && (
              <CheckOutDialog
                record={record}
                trigger={
                  <Button variant="primary" size="lg">
                    <LogOut className="h-4 w-4" />
                    Отметить уход
                  </Button>
                }
              />
            )}
            {record && !record.is_open && !record.confirmed && (
              <RecordEditDialog
                record={record}
                asManager={false}
                trigger={
                  <Button variant="secondary" size="md">
                    <Pencil className="h-3.5 w-3.5" />
                    Изменить отчёт
                  </Button>
                }
              />
            )}
          </div>
        </div>
        {record?.work_summary && (
          <p className="mt-4 border-t border-hairline pt-4 text-[13px] text-ink-2 whitespace-pre-line">
            {record.work_summary}
          </p>
        )}
      </Panel>
    </div>
  );
}

function TodayHeadline({
  record,
  lateAfter,
}: {
  record: AttendanceRecord | null;
  lateAfter: string;
}) {
  if (!record) {
    return (
      <>
        <h2 className="font-display text-[20px] text-ink">Вы ещё не отметились</h2>
        <p className="text-[13px] text-ink-3 mt-1">
          Понадобятся камера и снимок всего экрана. В офисе после {lateAfter} — опоздание.
        </p>
      </>
    );
  }
  const meta = ATTENDANCE_STATUS_META[record.status];
  return (
    <>
      <h2 className="font-display text-[20px] text-ink flex flex-wrap items-center gap-2">
        {record.check_in_at ? (
          <>
            Пришли в {formatAttendanceTime(record.check_in_at)}
            {record.check_out_at && <> · ушли в {formatAttendanceTime(record.check_out_at)}</>}
          </>
        ) : (
          meta.label
        )}
        <Badge tone={meta.tone}>{meta.label}</Badge>
      </h2>
      <p className="text-[13px] text-ink-3 mt-1">
        {record.is_open
          ? "Не забудьте вечером отметить уход и написать, что сделали."
          : record.worked_hours !== null
          ? `Отработано ${formatHours(record.worked_hours)}.`
          : record.comment || "Отметка сохранена."}
        {record.confirmed && " Подтверждено руководителем."}
      </p>
    </>
  );
}

/* ------------------------------ Stats ------------------------------ */

function SummaryStats({ summary }: { summary?: AttendanceSummary }) {
  const t = summary?.totals;
  const v = (n: number | undefined) => (t ? String(n ?? 0) : "—");
  return (
    <>
      <Stat label="Всего отметок" value={v(t?.total)} accent />
      <Stat label="Присутствует" value={v(t?.present)} />
      <Stat label="Опоздал" value={v(t?.late)} />
      <Stat label="Удалённо" value={v(t?.remote)} />
      <Stat label="Отсутствует" value={v(t?.absent)} />
      <Stat label="Больничный / отпуск" value={t ? String(t.sick + t.vacation) : "—"} />
      <Stat label="Подтверждено" value={v(t?.confirmed)} />
      <Stat label="Всего часов" value={t ? formatHours(t.hours) : "—"} />
    </>
  );
}

function Stat({ label, value, accent }: { label: string; value: string; accent?: boolean }) {
  return (
    <div
      className={cn(
        "bg-canvas border border-hairline rounded-lg px-4 py-3",
        accent && "bg-accent-soft border-accent/20"
      )}
    >
      <div className="text-[12px] text-ink-3 mb-1">{label}</div>
      <div
        className={cn(
          "font-display text-[18px] sm:text-[22px] tabular-nums",
          accent ? "text-accent-ink" : "text-ink"
        )}
      >
        {value}
      </div>
    </div>
  );
}

function ByUserPanel({
  summary,
  active,
  onSelect,
}: {
  summary: AttendanceSummary;
  active: number | null;
  onSelect: (userId: number) => void;
}) {
  return (
    <Panel className="mb-6">
      <PanelHeader>
        <PanelTitle>По сотрудникам</PanelTitle>
        <span className="text-[12px] text-ink-3">нажмите, чтобы отфильтровать журнал</span>
      </PanelHeader>
      <PanelBody className="p-0">
        <Table>
          <THead>
            <TR>
              <TH>Сотрудник</TH>
              <TH className="text-right">Отметок</TH>
              <TH className="text-right">Опозданий</TH>
              <TH className="text-right hidden sm:table-cell">Удалённо</TH>
              <TH className="text-right hidden sm:table-cell">Отсутствий</TH>
              <TH className="text-right">Часов</TH>
              <TH className="text-right hidden md:table-cell">Средняя смена</TH>
            </TR>
          </THead>
          <tbody>
            {summary.by_user.map((row) => {
              const shifts = row.present + row.late + row.remote;
              return (
                <TR
                  key={row.user}
                  onClick={() => onSelect(row.user)}
                  className={cn("cursor-pointer", active === row.user && "bg-accent-soft")}
                >
                  <TD className="text-ink whitespace-nowrap">{row.user_name}</TD>
                  <TD className="text-right tabular-nums">{row.total}</TD>
                  <TD className={cn("text-right tabular-nums", row.late > 0 && "text-tag-yellow-fg")}>
                    {row.late}
                  </TD>
                  <TD className="text-right tabular-nums hidden sm:table-cell">{row.remote}</TD>
                  <TD className="text-right tabular-nums hidden sm:table-cell">
                    {row.absent + row.sick + row.vacation}
                  </TD>
                  <TD className="text-right tabular-nums whitespace-nowrap">{formatHours(row.hours)}</TD>
                  <TD className="text-right tabular-nums whitespace-nowrap hidden md:table-cell">
                    {shifts > 0 ? formatHours(Math.round((row.hours / shifts) * 10) / 10) : "—"}
                  </TD>
                </TR>
              );
            })}
          </tbody>
        </Table>
      </PanelBody>
    </Panel>
  );
}

/* ------------------------------ Journal ------------------------------ */

function RecordRow({ r, canManage }: { r: AttendanceRecord; canManage: boolean }) {
  const qc = useQueryClient();
  const meta = ATTENDANCE_STATUS_META[r.status];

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

  const canEditOwn = !canManage && !r.confirmed;
  const caption = `${r.user_name} · ${formatWorkday(r.date)}`;

  return (
    <TR>
      <TD className="text-ink-2 whitespace-nowrap">{formatWorkday(r.date)}</TD>
      {canManage && <TD className="text-ink whitespace-nowrap">{r.user_name}</TD>}
      <TD>
        <Badge tone={meta.tone}>{meta.label}</Badge>
      </TD>
      <TD className="text-right tabular-nums whitespace-nowrap">{formatAttendanceTime(r.check_in_at)}</TD>
      <TD className="text-right tabular-nums whitespace-nowrap">
        {r.is_open ? (
          <span className="text-ink-4">на работе</span>
        ) : (
          formatAttendanceTime(r.check_out_at)
        )}
      </TD>
      <TD className="text-right tabular-nums whitespace-nowrap hidden sm:table-cell">{formatHours(r.worked_hours)}</TD>
      <TD className="hidden md:table-cell">
        {r.check_in_at ? (
          <div className="flex gap-1.5">
            <CaptureThumb recordId={r.id} kind="photo" available={r.has_photo} caption={caption} />
            <CaptureThumb
              recordId={r.id}
              kind="screenshot"
              available={r.has_screenshot}
              caption={caption}
            />
          </div>
        ) : (
          <span className="text-ink-4">—</span>
        )}
      </TD>
      <TD className="hidden lg:table-cell min-w-[220px] max-w-[320px]">
        <p className="text-[13px] text-ink-2 line-clamp-2 whitespace-pre-line" title={r.work_summary}>
          {r.work_summary || r.comment || <span className="text-ink-4">—</span>}
        </p>
      </TD>
      <TD>
        {canManage ? (
          <button
            type="button"
            onClick={() => confirm.mutate()}
            disabled={confirm.isPending}
            title={r.confirmed ? `Подтвердил: ${r.confirmed_by_name}. Нажмите, чтобы снять.` : "Подтвердить"}
            className={cn(
              "inline-flex items-center gap-1 h-7 px-2 rounded-md text-[12px] transition-colors",
              r.confirmed
                ? "bg-tag-green-bg text-tag-green-fg hover:opacity-80"
                : "border border-hairline-strong text-ink-3 hover:text-ink hover:bg-surface-2"
            )}
          >
            {r.confirmed ? <CircleCheck className="h-3.5 w-3.5" /> : <ShieldCheck className="h-3.5 w-3.5" />}
            {r.confirmed ? "Подтверждено" : "Подтвердить"}
          </button>
        ) : r.confirmed ? (
          <Badge tone="green">Подтверждено</Badge>
        ) : (
          <span className="text-[12px] text-ink-4">ожидает</span>
        )}
      </TD>
      <TD>
        <div className="flex items-center justify-end gap-1">
          {(canManage || canEditOwn) && (
            <RecordEditDialog
              record={r}
              asManager={canManage}
              trigger={
                <button
                  type="button"
                  title={canManage ? "Исправить" : "Изменить отчёт"}
                  className="h-7 w-7 grid place-items-center rounded text-ink-3 hover:text-ink hover:bg-surface-2 transition-colors"
                >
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
                if (confirm.isPending) return;
                if (window.confirm(`Удалить отметку «${r.user_name}» за ${formatWorkday(r.date)}? Фото и снимок экрана тоже удалятся.`)) {
                  remove.mutate();
                }
              }}
              className="h-7 w-7 grid place-items-center rounded text-ink-3 hover:text-danger hover:bg-tag-red-bg/30 transition-colors"
            >
              <Trash2 className="h-3.5 w-3.5" />
            </button>
          )}
        </div>
      </TD>
    </TR>
  );
}

function FilterField({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="w-full md:w-auto">
      <label className="text-[12px] font-medium text-ink-2 mb-1.5 block">{label}</label>
      {children}
    </div>
  );
}
