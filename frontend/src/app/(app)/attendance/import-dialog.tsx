"use client";

import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { FileSpreadsheet, Loader2, Upload } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogHeader } from "@/components/ui/dialog";
import { asApiError } from "@/lib/api";
import { ATTENDANCE_STATUS_META, formatWorkday } from "@/lib/attendance-meta";
import { attendance } from "@/lib/endpoints";
import type { AttendanceImportResult, AttendanceImportRow } from "@/lib/types";
import { cn, plural } from "@/lib/utils";
import { invalidateAttendance } from "./record-dialogs";

const ACTION_LABEL: Record<AttendanceImportRow["action"], string> = {
  create: "загрузится",
  exists: "уже есть",
  skip_no_user: "нет сотрудника",
  skip_empty: "пустая строка",
};

/** Managers bring the old Google Sheet in: upload .xlsx → preview → import. */
export function ImportSheetDialog() {
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const [file, setFile] = useState<File | null>(null);
  const [mapping, setMapping] = useState<Record<string, number | null>>({});
  const [preview, setPreview] = useState<AttendanceImportResult | null>(null);

  const run = useMutation({
    mutationFn: (args: { file: File; mapping: Record<string, number | null>; commit: boolean }) =>
      attendance.importSheet(args.file, args.mapping, args.commit),
    onSuccess: (result) => {
      if (result.committed) {
        invalidateAttendance(qc);
        toast.success(`Загружено отметок: ${result.created}.`);
        close();
        return;
      }
      setPreview(result);
      setMapping(Object.fromEntries(result.people.map((p) => [p.name, p.user])));
    },
    onError: (err) => toast.error(asApiError(err).message),
  });

  function close() {
    setOpen(false);
    setFile(null);
    setPreview(null);
    setMapping({});
  }

  function choose(next: File | null) {
    setFile(next);
    setPreview(null);
    if (next) run.mutate({ file: next, mapping: {}, commit: false });
  }

  function remap(name: string, user: number | null) {
    const next = { ...mapping, [name]: user };
    setMapping(next);
    if (file) run.mutate({ file, mapping: next, commit: false });
  }

  const toCreate = preview?.rows.filter((r) => r.action === "create").length ?? 0;

  return (
    <Dialog open={open} onOpenChange={(v) => (v ? setOpen(true) : close())}>
      <Button
        variant="secondary"
        size="md"
        className="font-semibold [&_svg]:stroke-[2.25]"
        onClick={() => setOpen(true)}
      >
        <FileSpreadsheet className="h-4 w-4" />
        Импорт из таблицы
      </Button>
      <DialogContent className="max-w-[880px]">
        <DialogHeader
          title="Импорт из Google-таблицы"
          description="Скачайте таблицу «Отметка»: Файл → Скачать → Microsoft Excel (.xlsx), и выберите файл. Сначала покажем, что загрузится; уже существующие отметки не трогаем."
        />

        <label className="mt-4 flex items-center gap-3 rounded-lg border border-dashed border-hairline-strong p-4 cursor-pointer hover:bg-surface">
          <Upload className="h-5 w-5 text-ink-3" />
          <span className="text-[14px] text-ink-2 flex-1 truncate">
            {file ? file.name : "Выбрать файл .xlsx"}
          </span>
          {run.isPending && <Loader2 className="h-4 w-4 animate-spin text-ink-3" />}
          <input
            type="file"
            accept=".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            className="sr-only"
            onChange={(e) => choose(e.target.files?.[0] ?? null)}
          />
        </label>

        {preview && (
          <div className="mt-5 flex flex-col gap-5">
            <section>
              <h3 className="text-[13px] font-semibold text-ink mb-2">Кто есть кто</h3>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                {preview.people.map((p) => (
                  <label key={p.name} className="flex items-center gap-2 text-[13px]">
                    <span className="w-[160px] truncate text-ink-2" title={p.name}>
                      {p.name} <span className="text-ink-4">({p.rows})</span>
                    </span>
                    <select
                      value={mapping[p.name] ?? ""}
                      onChange={(e) => remap(p.name, e.target.value ? Number(e.target.value) : null)}
                      className={cn(
                        "flex-1 h-8 rounded-md border bg-canvas px-2 text-[13px]",
                        mapping[p.name] ? "border-hairline-strong" : "border-tag-red-fg/50 text-tag-red-fg"
                      )}
                    >
                      <option value="">— не загружать —</option>
                      {preview.users.map((u) => (
                        <option key={u.id} value={u.id}>
                          {u.name}
                        </option>
                      ))}
                    </select>
                  </label>
                ))}
              </div>
            </section>

            <section className="max-h-[340px] overflow-auto rounded-lg border border-hairline">
              <table className="w-full text-[13px]">
                <thead className="sticky top-0 bg-surface text-ink-2">
                  <tr className="[&>th]:px-3 [&>th]:py-2 [&>th]:text-left [&>th]:font-semibold">
                    <th>Дата</th>
                    <th>Сотрудник</th>
                    <th>Статус</th>
                    <th>Время</th>
                    <th>Фото</th>
                    <th>Итог</th>
                  </tr>
                </thead>
                <tbody>
                  {preview.rows.map((r) => (
                    <tr
                      key={r.row}
                      className={cn(
                        "border-t border-hairline [&>td]:px-3 [&>td]:py-1.5",
                        r.action !== "create" && "text-ink-4"
                      )}
                    >
                      <td className="whitespace-nowrap">{formatWorkday(r.date)}</td>
                      <td className="whitespace-nowrap">{r.user_name ?? r.name}</td>
                      <td>
                        {r.status ? (
                          <Badge tone={ATTENDANCE_STATUS_META[r.status].tone}>{r.status_label}</Badge>
                        ) : (
                          "—"
                        )}
                      </td>
                      <td className="whitespace-nowrap tabular-nums">
                        {r.check_in ?? "—"} → {r.check_out ?? "—"}
                        {r.problems.length > 0 && (
                          <span className="block text-[11px] text-tag-red-fg">{r.problems.join("; ")}</span>
                        )}
                      </td>
                      <td>{r.has_photo ? "есть" : "—"}</td>
                      <td className="whitespace-nowrap font-medium">
                        <span className={r.action === "create" ? "text-tag-green-fg" : undefined}>
                          {ACTION_LABEL[r.action]}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </section>

            <div className="flex items-center justify-end gap-2">
              <Button variant="ghost" className="font-semibold" onClick={close}>
                Отмена
              </Button>
              <Button
                variant="primary"
                className="font-semibold [&_svg]:stroke-[2.25]"
                disabled={!file || toCreate === 0 || run.isPending}
                onClick={() => file && run.mutate({ file, mapping, commit: true })}
              >
                {run.isPending ? <Loader2 className="h-4 w-4 animate-spin" /> : <Upload className="h-4 w-4" />}
                Загрузить {toCreate} {plural(toCreate, "отметку", "отметки", "отметок")}
              </Button>
            </div>
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}
