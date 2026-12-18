"use client";

/**
 * Browser capture for attendance check-in:
 *  - a still from the front camera (getUserMedia; the browser remembers the
 *    permission per site after the first "Allow");
 *  - a screenshot of the whole screen (getDisplayMedia; browsers always show
 *    their own "choose what to share" picker, it cannot be skipped).
 * Both are returned as downscaled JPEG blobs, ready to upload.
 */

export class CaptureError extends Error {}

const CAMERA_MAX_WIDTH = 1280;
const SCREEN_MAX_WIDTH = 1920;

export function isScreenCaptureSupported(): boolean {
  return (
    typeof navigator !== "undefined" &&
    typeof navigator.mediaDevices?.getDisplayMedia === "function"
  );
}

export async function openFrontCamera(): Promise<MediaStream> {
  if (typeof navigator === "undefined" || !navigator.mediaDevices?.getUserMedia) {
    throw new CaptureError(
      "Браузер не даёт доступ к камере. Откройте CRM в Chrome, Edge или Firefox по адресу https://…"
    );
  }
  try {
    return await navigator.mediaDevices.getUserMedia({
      video: {
        facingMode: "user",
        width: { ideal: 1280 },
        height: { ideal: 720 },
      },
      audio: false,
    });
  } catch (err) {
    throw new CaptureError(cameraErrorMessage(err));
  }
}

function cameraErrorMessage(err: unknown): string {
  const name = err instanceof DOMException ? err.name : "";
  switch (name) {
    case "NotAllowedError":
    case "SecurityError":
      return "Доступ к камере запрещён. Нажмите на значок камеры в адресной строке, разрешите доступ и попробуйте снова.";
    case "NotFoundError":
    case "OverconstrainedError":
      return "Камера не найдена. Подключите веб-камеру и попробуйте снова.";
    case "NotReadableError":
      return "Камера занята другим приложением (Zoom, Meet…). Закройте его и попробуйте снова.";
    default:
      return "Не удалось включить камеру.";
  }
}

/** Reads a Blob as a data: URL (no object URL to revoke, safe across re-mounts). */
export function blobToDataUrl(blob: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = () => reject(new CaptureError("Не удалось прочитать снимок."));
    reader.readAsDataURL(blob);
  });
}

export function stopStream(stream: MediaStream | null | undefined) {
  stream?.getTracks().forEach((track) => track.stop());
}

/** Draws the current video frame to a JPEG, scaled down to maxWidth. */
export function frameToJpeg(
  video: HTMLVideoElement,
  maxWidth: number,
  quality = 0.85
): Promise<Blob> {
  const width = video.videoWidth;
  const height = video.videoHeight;
  if (!width || !height) {
    return Promise.reject(new CaptureError("Изображение ещё не готово, попробуйте снова."));
  }
  const scale = Math.min(1, maxWidth / width);
  const canvas = document.createElement("canvas");
  canvas.width = Math.round(width * scale);
  canvas.height = Math.round(height * scale);
  const ctx = canvas.getContext("2d");
  if (!ctx) return Promise.reject(new CaptureError("Не удалось обработать снимок."));
  ctx.drawImage(video, 0, 0, canvas.width, canvas.height);
  return new Promise((resolve, reject) =>
    canvas.toBlob(
      (blob) =>
        blob ? resolve(blob) : reject(new CaptureError("Не удалось сохранить снимок.")),
      "image/jpeg",
      quality
    )
  );
}

export function cameraStill(video: HTMLVideoElement): Promise<Blob> {
  return frameToJpeg(video, CAMERA_MAX_WIDTH);
}

/**
 * Asks the user to share the whole screen and returns one frame of it.
 * Must be called straight from a click handler (browsers require a user gesture).
 */
export async function captureWholeScreen(): Promise<Blob> {
  if (!isScreenCaptureSupported()) {
    throw new CaptureError(
      "Этот браузер не умеет делать снимок экрана. Отметьтесь с компьютера в Chrome, Edge или Firefox."
    );
  }

  let stream: MediaStream;
  try {
    stream = await navigator.mediaDevices.getDisplayMedia({
      video: { displaySurface: "monitor" },
      audio: false,
      // Chromium hints: offer the whole screen, hide this tab from the list.
      selfBrowserSurface: "exclude",
      surfaceSwitching: "exclude",
      monitorTypeSurfaces: "include",
    } as DisplayMediaStreamOptions);
  } catch (err) {
    const name = err instanceof DOMException ? err.name : "";
    if (name === "NotAllowedError") {
      throw new CaptureError(
        "Снимок экрана отменён. Если окно выбора не появилось, на Mac разрешите браузеру запись экрана: Системные настройки → Конфиденциальность и безопасность → Запись экрана."
      );
    }
    throw new CaptureError("Не удалось сделать снимок экрана.");
  }

  try {
    const [track] = stream.getVideoTracks();
    const surface = (track?.getSettings() as MediaTrackSettings & {
      displaySurface?: string;
    }).displaySurface;
    // Safari does not report the surface; Chrome/Edge/Firefox do.
    if (surface && surface !== "monitor") {
      throw new CaptureError(
        "Нужно выбрать «Весь экран», а не отдельное окно или вкладку. Попробуйте ещё раз."
      );
    }

    const video = document.createElement("video");
    video.muted = true;
    video.playsInline = true;
    video.srcObject = stream;
    await video.play();
    await waitForFrame(video);
    return await frameToJpeg(video, SCREEN_MAX_WIDTH, 0.8);
  } finally {
    stopStream(stream);
  }
}

/** Waits until the video has real pixels (the first frames can be black). */
async function waitForFrame(video: HTMLVideoElement) {
  const started = Date.now();
  while (!video.videoWidth && Date.now() - started < 3000) {
    await new Promise((r) => setTimeout(r, 50));
  }
  await new Promise((r) => setTimeout(r, 300));
}
