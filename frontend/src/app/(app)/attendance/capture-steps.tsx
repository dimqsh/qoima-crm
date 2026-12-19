"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { Camera, CircleCheck, Loader2, Monitor, RefreshCw, TriangleAlert } from "lucide-react";
import { Button } from "@/components/ui/button";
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

export interface CaptureResult {
  photo: Blob | null;
  screenshot: Blob | null;
}

/**
 * Front-camera photo + whole-screen shot, shared by check-in and check-out.
 * Lives inside the dialog content: mounting it turns the camera on, unmounting
 * (dialog closed) turns it off. Reports the captures through onChange.
 */
export function CaptureSteps({ onChange }: { onChange: (result: CaptureResult) => void }) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const [cameraOn, setCameraOn] = useState(false);
  const [cameraStarting, setCameraStarting] = useState(false);
  const [cameraError, setCameraError] = useState<string | null>(null);
  const [countdown, setCountdown] = useState<number | null>(null);
  const [photo, setPhoto] = useState<Blob | null>(null);
  const [photoUrl, setPhotoUrl] = useState<string | null>(null);

  const [screenshot, setScreenshot] = useState<Blob | null>(null);
  const [screenshotUrl, setScreenshotUrl] = useState<string | null>(null);
  const [screenBusy, setScreenBusy] = useState(false);
  const [screenError, setScreenError] = useState<string | null>(null);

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

  // Make sure the camera light goes off if the page unmounts mid-capture.
  useEffect(() => () => stopStream(streamRef.current), []);

  // Camera on as soon as the dialog opens (next tick, so a StrictMode
  // remount doesn't open it twice).
  useEffect(() => {
    const t = setTimeout(() => void startCamera(), 0);
    return () => clearTimeout(t);
  }, [startCamera]);

  useEffect(() => {
    onChange({ photo, screenshot });
  }, [photo, screenshot, onChange]);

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

  const screenSupported = isScreenCaptureSupported();
  return (
    <>
      <Step n={1} title="Фото с камеры" done={Boolean(photo)} icon={<Camera className="h-3.5 w-3.5" />}>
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
            // eslint-disable-next-line @next/next/no-img-element -- local preview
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
              <span className="font-display text-[64px] text-white drop-shadow">{countdown}</span>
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

      <Step
        n={2}
        title="Снимок всего экрана"
        done={Boolean(screenshot)}
        icon={<Monitor className="h-3.5 w-3.5" />}
      >
        {screenshotUrl ? (
          // eslint-disable-next-line @next/next/no-img-element -- local preview
          <img
            src={screenshotUrl}
            alt="Снимок экрана"
            className="w-full max-h-[220px] object-contain rounded-lg bg-surface-2 border border-hairline"
          />
        ) : (
          <p className="text-[13px] text-ink-3">
            Браузер спросит, чем поделиться: выберите <b>«Весь экран»</b>. Делается один кадр,
            запись экрана не ведётся.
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
    </>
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
