"use client";

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Camera, ImageOff, Loader2, Monitor } from "lucide-react";
import { Dialog, DialogContent, DialogHeader } from "@/components/ui/dialog";
import { attendance } from "@/lib/endpoints";
import { blobToDataUrl } from "@/lib/capture";
import type { AttendanceCaptureKind } from "@/lib/types";
import { cn } from "@/lib/utils";

type Kind = AttendanceCaptureKind;

const KIND_LABEL: Record<Kind, string> = {
  photo: "Фото с камеры · приход",
  screenshot: "Снимок экрана · приход",
  "out-photo": "Фото с камеры · уход",
  "out-screenshot": "Снимок экрана · уход",
};

/** A private capture, fetched with the auth header and kept as a data: URL. */
function useCaptureUrl(recordId: number, kind: Kind, enabled: boolean) {
  const q = useQuery({
    queryKey: ["attendance-capture", recordId, kind],
    queryFn: async () => blobToDataUrl(await attendance.capture(recordId, kind)),
    enabled,
    staleTime: 5 * 60 * 1000,
  });
  return { url: q.data ?? null, isLoading: q.isLoading, isError: q.isError };
}

export function CaptureThumb({
  recordId,
  kind,
  available,
  caption,
  size = "sm",
}: {
  recordId: number;
  kind: Kind;
  available: boolean;
  caption?: string;
  size?: "sm" | "md" | "lg";
}) {
  const [open, setOpen] = useState(false);
  const { url, isLoading, isError } = useCaptureUrl(recordId, kind, available);
  const Icon = kind.endsWith("photo") ? Camera : Monitor;
  const box = { sm: "h-9 w-12", md: "h-12 w-16", lg: "h-24 w-32" }[size];

  if (!available) {
    return (
      <span
        title={`${KIND_LABEL[kind]}: нет`}
        className={cn(
          box,
          "grid place-items-center rounded-md border border-dashed border-hairline-strong text-ink-5"
        )}
      >
        <Icon className="h-3.5 w-3.5" />
      </span>
    );
  }

  return (
    <>
      <button
        type="button"
        title={KIND_LABEL[kind]}
        onClick={() => setOpen(true)}
        className={cn(
          box,
          "relative overflow-hidden rounded-md border border-hairline-strong bg-surface-2 grid place-items-center hover:ring-2 hover:ring-accent/40 transition-shadow"
        )}
      >
        {url ? (
          // eslint-disable-next-line @next/next/no-img-element -- blob: URL of a private file
          <img src={url} alt={KIND_LABEL[kind]} className="h-full w-full object-cover" />
        ) : isError ? (
          <ImageOff className="h-3.5 w-3.5 text-ink-4" />
        ) : isLoading ? (
          <Loader2 className="h-3.5 w-3.5 animate-spin text-ink-4" />
        ) : (
          <Icon className="h-3.5 w-3.5 text-ink-4" />
        )}
      </button>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className="max-w-[min(1100px,calc(100vw-2rem))]">
          <DialogHeader eyebrow={caption} title={KIND_LABEL[kind]} />
          {url ? (
            // eslint-disable-next-line @next/next/no-img-element -- blob: URL of a private file
            <img
              src={url}
              alt={KIND_LABEL[kind]}
              className="w-full max-h-[75vh] object-contain rounded-md bg-surface-2"
            />
          ) : (
            <p className="text-[13px] text-ink-3 py-10 text-center">
              {isError ? "Не удалось загрузить снимок." : "Загрузка…"}
            </p>
          )}
        </DialogContent>
      </Dialog>
    </>
  );
}
