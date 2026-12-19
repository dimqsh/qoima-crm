"use client";

import { useCallback, useState } from "react";
import { useMutation, useQueryClient, type QueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { Loader2, LogOut, Save, Thermometer } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogHeader } from "@/components/ui/dialog";
import { Field, Input, Textarea } from "@/components/ui/input";
import { asApiError } from "@/lib/api";
import { attendance } from "@/lib/endpoints";
import {
  ABSENCE_OPTIONS,
  ATTENDANCE_STATUSES,
  ATTENDANCE_STATUS_META,
  companyToday,
  formatAttendanceTime,
  formatWorkday,
  fromTimeInput,
  toTimeInput,
} from "@/lib/attendance-meta";
import type {
  AttendanceAbsenceStatus,
  AttendanceRecord,
  AttendanceStatus,
} from "@/lib/types";
import { CaptureSteps, type CaptureResult } from "./capture-steps";

const SELECT_CLASS =
  "h-9 w-full bg-canvas border border-hairline-strong rounded-md px-3 text-[14px] text-ink hover:border-ink-5 focus:border-accent focus:shadow-[0_0_0_3px_rgba(35,131,226,0.18)] outline-none transition-all cursor-pointer";

export function invalidateAttendance(qc: QueryClient) {
  qc.invalidateQueries({ queryKey: ["attendance"] });
  qc.invalidateQueries({ queryKey: ["attendance-today"] });
  qc.invalidateQueries({ queryKey: ["attendance-summary"] });
}

function DialogActions({
  onCancel,
  pending,
  disabled,
  icon,
  label,
}: {
  onCancel: () => void;
  pending: boolean;
  disabled: boolean;
  icon: React.ReactNode;
  label: string;
}) {
  return (
    <div className="flex items-center justify-end gap-2 border-t border-hairline pt-3">
      <Button className="font-semibold [&_svg]:stroke-[2.25]" type="button" variant="ghost" size="md" onClick={onCancel}>
        Отмена
      </Button>
      <Button className="font-semibold [&_svg]:stroke-[2.25]" type="submit" variant="primary" size="md" disabled={disabled || pending}>
        {pending ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : icon}
        {label}
      </Button>
    </div>
  );
}

/* ----------------------------- Check-out ----------------------------- */

export function CheckOutDialog({
  trigger,
  record,
}: {
  trigger: React.ReactNode;
  record: AttendanceRecord;
}) {
  const [open, setOpen] = useState(false);
  const [summary, setSummary] = useState(record.work_summary);
  const [captures, setCaptures] = useState<CaptureResult>({ photo: null, screenshot: null });
  const onCaptures = useCallback((result: CaptureResult) => setCaptures(result), []);
  const ready = Boolean(captures.photo && captures.screenshot);
  const qc = useQueryClient();

  function handleOpenChange(next: boolean) {
    setOpen(next);
    setCaptures({ photo: null, screenshot: null });
    if (next) setSummary(record.work_summary);
  }

  const mutation = useMutation({
    mutationFn: () =>
      attendance.checkOut({
        work_summary: summary.trim(),
        photo: captures.photo!,
        screenshot: captures.screenshot!,
      }),
    onSuccess: (saved) => {
      invalidateAttendance(qc);
      toast.success(
        saved.worked_hours !== null
          ? `Уход отмечен. За день: ${saved.worked_hours.toLocaleString("ru-RU")} ч.`
          : "Уход отмечен."
      );
      handleOpenChange(false);
    },
    onError: (err) => toast.error(asApiError(err).message),
  });

  return (
    <Dialog open={open} onOpenChange={handleOpenChange}>
      <div onClick={() => handleOpenChange(true)}>{trigger}</div>
      <DialogContent className="max-w-[640px]">
        <DialogHeader
          eyebrow={`Отметки · Уход · ${formatWorkday(record.date)}`}
          title="Отметить уход"
          description={`Пришли в ${formatAttendanceTime(record.check_in_at)}. Система сделает фото с камеры и снимок экрана, время ухода поставится автоматически.`}
        />
        <form
          className="flex flex-col gap-4"
          onSubmit={(e) => {
            e.preventDefault();
            if (summary.trim() && ready) mutation.mutate();
          }}
        >
          <CaptureSteps onChange={onCaptures} />
          <Field label="Что было сделано за день">
            <Textarea
              value={summary}
              onChange={(e) => setSummary(e.target.value)}
              rows={5}
              required
              placeholder="Коротко по пунктам: какие задачи закрыли, что продвинули, что осталось"
            />
          </Field>
          <DialogActions
            onCancel={() => handleOpenChange(false)}
            pending={mutation.isPending}
            disabled={!summary.trim() || !ready}
            icon={<LogOut className="h-3.5 w-3.5" />}
            label="Отметить уход"
          />
        </form>
      </DialogContent>
    </Dialog>
  );
}

/* ------------------------------ Absence ------------------------------ */

export function AbsenceDialog({ trigger }: { trigger: React.ReactNode }) {
  const [open, setOpen] = useState(false);
  const [status, setStatus] = useState<AttendanceAbsenceStatus>("sick");
  const [date, setDate] = useState(companyToday());
  const [comment, setComment] = useState("");
  const qc = useQueryClient();

  const mutation = useMutation({
    mutationFn: () =>
      attendance.reportAbsence({ status, date, comment: comment.trim() }),
    onSuccess: () => {
      invalidateAttendance(qc);
      toast.success("Отсутствие отмечено.");
      setOpen(false);
    },
    onError: (err) => toast.error(asApiError(err).message),
  });

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <div
        onClick={() => {
          setStatus("sick");
          setDate(companyToday());
          setComment("");
          setOpen(true);
        }}
      >
        {trigger}
      </div>
      <DialogContent className="max-w-[500px]">
        <DialogHeader
          eyebrow="Отметки · Отсутствие"
          title="Не выйду на работу"
          description="Больничный, отпуск или другая причина. Можно отметить заранее."
        />
        <form
          className="flex flex-col gap-4"
          onSubmit={(e) => {
            e.preventDefault();
            if (comment.trim()) mutation.mutate();
          }}
        >
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <Field label="Причина">
              <select
                value={status}
                onChange={(e) => setStatus(e.target.value as AttendanceAbsenceStatus)}
                className={SELECT_CLASS}
              >
                {ABSENCE_OPTIONS.map((o) => (
                  <option key={o.value} value={o.value}>
                    {o.label}
                  </option>
                ))}
              </select>
            </Field>
            <Field label="Дата">
              <Input
                type="date"
                value={date}
                min={companyToday()}
                onChange={(e) => setDate(e.target.value)}
                required
              />
            </Field>
          </div>
          <Field label="Комментарий">
            <Textarea
              value={comment}
              onChange={(e) => setComment(e.target.value)}
              rows={3}
              required
              placeholder="Например: температура, взял отгул по семейным обстоятельствам"
            />
          </Field>
          <DialogActions
            onCancel={() => setOpen(false)}
            pending={mutation.isPending}
            disabled={!comment.trim() || !date}
            icon={<Thermometer className="h-3.5 w-3.5" />}
            label="Отметить"
          />
        </form>
      </DialogContent>
    </Dialog>
  );
}

/* ------------------------------- Edit -------------------------------- */

export function RecordEditDialog({
  trigger,
  record,
  asManager,
}: {
  trigger: React.ReactNode;
  record: AttendanceRecord;
  /** Managers can correct status and times; employees only their texts. */
  asManager: boolean;
}) {
  const [open, setOpen] = useState(false);
  const [status, setStatus] = useState<AttendanceStatus>(record.status);
  const [checkIn, setCheckIn] = useState(toTimeInput(record.check_in_at));
  const [checkOut, setCheckOut] = useState(toTimeInput(record.check_out_at));
  const [summary, setSummary] = useState(record.work_summary);
  const [comment, setComment] = useState(record.comment);
  const qc = useQueryClient();

  function openDialog() {
    setStatus(record.status);
    setCheckIn(toTimeInput(record.check_in_at));
    setCheckOut(toTimeInput(record.check_out_at));
    setSummary(record.work_summary);
    setComment(record.comment);
    setOpen(true);
  }

  const mutation = useMutation({
    mutationFn: () => {
      if (!asManager) {
        return attendance.update(record.id, {
          work_summary: summary.trim(),
          comment: comment.trim(),
        });
      }
      const inIso = fromTimeInput(record.date, checkIn);
      return attendance.update(record.id, {
        status,
        check_in_at: inIso,
        check_out_at: fromTimeInput(record.date, checkOut, inIso),
        work_summary: summary.trim(),
        comment: comment.trim(),
      });
    },
    onSuccess: () => {
      invalidateAttendance(qc);
      toast.success("Отметка сохранена.");
      setOpen(false);
    },
    onError: (err) => toast.error(asApiError(err).message),
  });

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <div onClick={openDialog}>{trigger}</div>
      <DialogContent className="max-w-[560px]">
        <DialogHeader
          eyebrow={`Отметки · ${record.user_name} · ${formatWorkday(record.date)}`}
          title={asManager ? "Исправить отметку" : "Изменить отчёт"}
          description={
            asManager
              ? "Время — по Алматы. Если уход раньше прихода, он считается следующим днём."
              : "Время прихода и ухода может исправить только руководитель."
          }
        />
        <form
          className="flex flex-col gap-4"
          onSubmit={(e) => {
            e.preventDefault();
            mutation.mutate();
          }}
        >
          {asManager && (
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
              <Field label="Статус">
                <select
                  value={status}
                  onChange={(e) => setStatus(e.target.value as AttendanceStatus)}
                  className={SELECT_CLASS}
                >
                  {ATTENDANCE_STATUSES.map((s) => (
                    <option key={s} value={s}>
                      {ATTENDANCE_STATUS_META[s].label}
                    </option>
                  ))}
                </select>
              </Field>
              <Field label="Приход">
                <Input
                  type="time"
                  value={checkIn}
                  onChange={(e) => setCheckIn(e.target.value)}
                />
              </Field>
              <Field label="Уход">
                <Input
                  type="time"
                  value={checkOut}
                  disabled={!checkIn}
                  onChange={(e) => setCheckOut(e.target.value)}
                />
              </Field>
            </div>
          )}
          <Field label="Что было сделано за день">
            <Textarea
              value={summary}
              onChange={(e) => setSummary(e.target.value)}
              rows={5}
            />
          </Field>
          <Field label="Комментарий / причина">
            <Textarea
              value={comment}
              onChange={(e) => setComment(e.target.value)}
              rows={2}
            />
          </Field>
          <DialogActions
            onCancel={() => setOpen(false)}
            pending={mutation.isPending}
            disabled={false}
            icon={<Save className="h-3.5 w-3.5" />}
            label="Сохранить"
          />
        </form>
      </DialogContent>
    </Dialog>
  );
}
