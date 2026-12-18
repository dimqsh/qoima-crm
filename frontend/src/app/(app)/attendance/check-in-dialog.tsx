"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import {
  Camera,
  CircleCheck,
  House,
  Loader2,
  LogIn,
  Monitor,
  RefreshCw,
  TriangleAlert,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogHeader } from "@/components/ui/dialog";
import { Field, Textarea } from "@/components/ui/input";
import { asApiError } from "@/lib/api";
import { attendance } from "@/lib/endpoints";
import {
  CaptureError,
  blobToDataUrl,
  cameraStill,
  captureWholeScreen,
  isScreenCaptureSupported,
  openFrontCamera,
  stopStream,
} from "@/lib/capture";
import { cn } from "@/lib/utils";

const COUNTDOWN_SECONDS = 3;

function messageOf(err: unknown) {
  return err instanceof CaptureError ? err.message : "Что-то пошло не так.";
}

export function CheckInDialog({
  trigger,
  lateAfter,
}: {
  trigger: React.ReactNode;
  lateAfter: string;
}) {
  const [open, setOpen] = useState(false);
  const qc = useQueryClient();

  // Camera
  const videoRef = useRef<HTMLVideoElement>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const [cameraOn, setCameraOn] = useState(false);
  const [cameraStarting, setCameraStarting] = useState(false);
  const [cameraError, setCameraError] = useState<string | null>(null);
  const [countdown, setCountdown] = useState<number | null>(null);
  const [photo, setPhoto] = useState<Blob | null>(null);

  // Screen
  const [screenshot, setScreenshot] = useState<Blob | null>(null);
  const [screenBusy, setScreenBusy] = useState(false);
  const [screenError, setScreenError] = useState<string | null>(null);

  const [remote, setRemote] = useState(false);
  const [comment, setComment] = useState("");

  const [photoUrl, setPhotoUrl] = useState<string | null>(null);
  const [screenshotUrl, setScreenshotUrl] = useState<string | null>(null);

  const stopCamera = useCallback(() => {
    stopStream(streamRef.current);
    streamRef.current = null;
    setCameraOn(false);
    setCountdown(null);
  }, []);

  const startCamera = useCallback(async () => {
    setCameraError(null);
    setPhoto(null);
    setPhotoUrl(null);
    setCameraStarting(true);
    try {
      const stream = await openFrontCamera();
      streamRef.current = stream;
      setCameraOn(true);
    } catch (err) {
      setCameraError(messageOf(err));
    } finally {
      setCameraStarting(false);
    }
  }, []);

  // Attach the live stream once the <video> is rendered.
  useEffect(() => {
    if (cameraOn && videoRef.current && streamRef.current) {
      videoRef.current.srcObject = streamRef.current;
      videoRef.current.play().catch(() => undefined);
    }
  }, [cameraOn]);

  // Countdown, then the system takes the photo by itself.
  useEffect(() => {
    if (countdown === null) return;
    if (countdown > 0) {
      const t = setTimeout(() => setCountdown(countdown - 1), 1000);
      return () => clearTimeout(t);
    }
    const video = videoRef.current;
    if (!video) return;
    cameraStill(video)
      .then(async (blob) => {
        setPhoto(blob);
        setPhotoUrl(await blobToDataUrl(blob));
        stopCamera();
      })
      .catch((err) => {
        setCameraError(messageOf(err));
        stopCamera();
      });
  }, [countdown, stopCamera]);

  function reset() {
    stopCamera();
    setCameraError(null);
    setPhoto(null);
    setPhotoUrl(null);
    setScreenshot(null);
    setScreenshotUrl(null);
    setScreenError(null);
    setRemote(false);
    setComment("");
  }

  function handleOpenChange(next: boolean) {
    setOpen(next);
    if (next) {
      reset();
      void startCamera();
    } else {
      reset();
    }
  }

  // Make sure the camera light goes off if the page unmounts mid-capture.
  useEffect(() => () => stopStream(streamRef.current), []);

  async function takeScreenshot() {
    setScreenError(null);
    setScreenBusy(true);
    try {
      const blob = await captureWholeScreen();
      setScreenshot(blob);
      setScreenshotUrl(await blobToDataUrl(blob));
    } catch (err) {
      setScreenError(messageOf(err));
    } finally {
      setScreenBusy(false);
    }
  }

  const submit = useMutation({
    mutationFn: () =>
      attendance.checkIn({
        photo: photo!,
        screenshot: screenshot!,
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

  const screenSupported = isScreenCaptureSupported();
  const ready = Boolean(photo && screenshot);

  return (
    <Dialog open={open} onOpenChange={handleOpenChange}>
      <div onClick={() => handleOpenChange(true)}>{trigger}</div>
      <DialogContent className="max-w-[640px]">
        <DialogHeader
          eyebrow="Отметки · Приход"
          title="Отметить приход"
          description={`Система сама сделает фото с камеры и снимок экрана. Время ставится автоматически; в офисе после ${lateAfter} приход считается опозданием.`}
        />

        {/* Step 1 — camera */}
        <Step
          n={1}
          title="Фото с камеры"
          done={Boolean(photo)}
          icon={<Camera className="h-3.5 w-3.5" />}
        >
          <div className="relative aspect-video w-full overflow-hidden rounded-lg bg-surface-2 border border-hairline">
            {cameraOn && (
              <video
                ref={videoRef}
                muted
                playsInline
                onLoadedData={() => setCountdown(COUNTDOWN_SECONDS)}
                className="h-full w-full object-cover -scale-x-100"
              />
            )}
            {!cameraOn && photoUrl && (
              // eslint-disable-next-line @next/next/no-img-element -- local blob preview
              <img src={photoUrl} alt="Фото с камеры" className="h-full w-full object-cover" />
            )}
            {!cameraOn && !photoUrl && (
              <div className="absolute inset-0 grid place-items-center p-6 text-center">
                {cameraStarting ? (
                  <span className="flex items-center gap-2 text-[13px] text-ink-3">
                    <Loader2 className="h-4 w-4 animate-spin" />
                    Включаем камеру… Разрешите доступ, если браузер спросит.
                  </span>
                ) : cameraError ? (
                  <ErrorText text={cameraError} />
                ) : null}
              </div>
            )}
            {countdown !== null && countdown > 0 && (
              <div className="absolute inset-0 grid place-items-center bg-ink/20">
                <span className="font-display text-[64px] text-white drop-shadow">
                  {countdown}
                </span>
              </div>
            )}
          </div>
          {(photo || cameraError) && !cameraOn && (
            <Button
              type="button"
              variant="ghost"
              size="sm"
              className="mt-2 font-semibold [&_svg]:stroke-[2.25]"
              onClick={() => void startCamera()}
            >
              <RefreshCw className="h-3.5 w-3.5" />
              {photo ? "Переснять" : "Попробовать снова"}
            </Button>
          )}
        </Step>

        {/* Step 2 — screen */}
        <Step
          n={2}
          title="Снимок всего экрана"
          done={Boolean(screenshot)}
          icon={<Monitor className="h-3.5 w-3.5" />}
        >
          {screenshotUrl ? (
            // eslint-disable-next-line @next/next/no-img-element -- local blob preview
            <img
              src={screenshotUrl}
              alt="Снимок экрана"
              className="w-full max-h-[220px] object-contain rounded-lg bg-surface-2 border border-hairline"
            />
          ) : (
            <p className="text-[13px] text-ink-3">
              Браузер спросит, чем поделиться: выберите <b>«Весь экран»</b>. Делается
              один кадр, запись экрана не ведётся.
            </p>
          )}
          {!screenSupported && (
            <ErrorText text="Этот браузер не умеет делать снимок экрана. Отметьтесь с компьютера в Chrome, Edge или Firefox." />
          )}
          {screenError && <ErrorText text={screenError} />}
          {screenSupported && (
            <Button
              type="button"
              variant={screenshot ? "ghost" : "secondary"}
              size="sm"
              className="mt-2 font-semibold [&_svg]:stroke-[2.25]"
              disabled={screenBusy}
              onClick={() => void takeScreenshot()}
            >
              {screenBusy ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : screenshot ? (
                <RefreshCw className="h-3.5 w-3.5" />
              ) : (
                <Monitor className="h-3.5 w-3.5" />
              )}
              {screenshot ? "Переснять экран" : "Сделать снимок экрана"}
            </Button>
          )}
        </Step>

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

function Step({
  n,
  title,
  done,
  icon,
  children,
}: {
  n: number;
  title: string;
  done: boolean;
  icon: React.ReactNode;
  children: React.ReactNode;
}) {
  return (
    <section className="flex flex-col gap-2">
      <h3 className="flex items-center gap-2 text-[13px] font-medium text-ink">
        <span
          className={cn(
            "grid h-5 w-5 place-items-center rounded-full text-[11px]",
            done ? "bg-tag-green-bg text-tag-green-fg" : "bg-surface-3 text-ink-3"
          )}
        >
          {done ? <CircleCheck className="h-3.5 w-3.5" /> : n}
        </span>
        <span className="text-ink-3">{icon}</span>
        {title}
      </h3>
      {children}
    </section>
  );
}

function ErrorText({ text }: { text: string }) {
  return (
    <p className="mt-1 flex items-start gap-2 text-[13px] text-danger">
      <TriangleAlert className="h-3.5 w-3.5 mt-0.5 shrink-0" />
      <span>{text}</span>
    </p>
  );
}
