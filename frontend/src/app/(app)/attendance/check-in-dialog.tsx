"use client";

import { useCallback, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { House, Loader2, LogIn } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogHeader } from "@/components/ui/dialog";
import { Field, Textarea } from "@/components/ui/input";
import { asApiError } from "@/lib/api";
import { attendance } from "@/lib/endpoints";
import { CaptureSteps, type CaptureResult } from "./capture-steps";

export function CheckInDialog({
  trigger,
  lateAfter,
}: {
  trigger: React.ReactNode;
  lateAfter: string;
}) {
  const [open, setOpen] = useState(false);
  const qc = useQueryClient();
  const [captures, setCaptures] = useState<CaptureResult>({ photo: null, screenshot: null });
  const onCaptures = useCallback((result: CaptureResult) => setCaptures(result), []);
  const [remote, setRemote] = useState(false);
  const [comment, setComment] = useState("");

  function handleOpenChange(next: boolean) {
    setOpen(next);
    setCaptures({ photo: null, screenshot: null });
    setRemote(false);
    setComment("");
  }

  const submit = useMutation({
    mutationFn: () =>
      attendance.checkIn({
        photo: captures.photo!,
        screenshot: captures.screenshot!,
        remote,
        comment: comment.trim() || undefined,
      }),
    onSuccess: (record) => {
      qc.invalidateQueries({ queryKey: ["attendance"] });
      qc.invalidateQueries({ queryKey: ["attendance-today"] });
      qc.invalidateQueries({ queryKey: ["attendance-summary"] });
      toast.success(
        record.status === "late"
          ? "Приход отмечен. Отмечено опоздание."
          : "Приход отмечен."
      );
      handleOpenChange(false);
    },
    onError: (err) => toast.error(asApiError(err).message),
  });

  const ready = Boolean(captures.photo && captures.screenshot);

  return (
    <Dialog open={open} onOpenChange={handleOpenChange}>
      <div onClick={() => handleOpenChange(true)}>{trigger}</div>
      <DialogContent className="max-w-[640px]">
        <DialogHeader
          eyebrow="Отметки · Приход"
          title="Отметить приход"
          description={`Система сама сделает фото с камеры и снимок экрана. Время ставится автоматически; в офисе после ${lateAfter} приход считается опозданием.`}
        />

        <CaptureSteps onChange={onCaptures} />

        {/* Step 3 — where and submit */}
        <div className="flex flex-col gap-3 border-t border-hairline pt-3">
          <label className="flex items-center gap-2 text-[13px] text-ink-2 cursor-pointer select-none">
            <input
              type="checkbox"
              checked={remote}
              onChange={(e) => setRemote(e.target.checked)}
              className="h-3.5 w-3.5 accent-accent"
            />
            <House className="h-3.5 w-3.5 text-ink-3" />
            Сегодня работаю удалённо
          </label>
          <Field label="Комментарий" hint="Необязательно">
            <Textarea
              value={comment}
              onChange={(e) => setComment(e.target.value)}
              rows={2}
              placeholder="Например: с утра был на объекте"
            />
          </Field>
          <div className="flex items-center justify-end gap-2">
            <Button className="font-semibold [&_svg]:stroke-[2.25]"
              type="button"
              variant="ghost"
              size="md"
              onClick={() => handleOpenChange(false)}
            >
              Отмена
            </Button>
            <Button className="font-semibold [&_svg]:stroke-[2.25]"
              type="button"
              variant="primary"
              size="md"
              disabled={!ready || submit.isPending}
              onClick={() => submit.mutate()}
            >
              {submit.isPending ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <LogIn className="h-3.5 w-3.5" />
              )}
              Отметить приход
            </Button>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}
