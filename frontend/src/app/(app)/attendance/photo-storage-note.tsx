"use client";

import { AlertTriangle, Send } from "lucide-react";
import { Panel } from "@/components/ui/card";
import type { AttendancePhotoStorage } from "@/lib/types";
import { plural } from "@/lib/utils";

/** Managers see where check-in photos are kept and how to plug the channel in. */
export function PhotoStorageNote({ storage }: { storage: AttendancePhotoStorage }) {
  if (storage.telegram_connected) {
    const moving = storage.pending_on_server;
    return (
      <p className="mb-4 flex items-center gap-2 text-[13px] text-ink-3">
        <Send className="h-3.5 w-3.5 text-accent" />
        Фото и снимки экрана хранятся в Telegram-канале
        <span className="font-semibold text-ink-2">«{storage.telegram_channel || "без названия"}»</span>
        {moving > 0 &&
          ` · переносится ещё ${moving} ${plural(moving, "отметка", "отметки", "отметок")} с сервера`}
      </p>
    );
  }

  const bot = storage.telegram_bot ? `@${storage.telegram_bot}` : "бота CRM";
  return (
    <Panel className="mb-4 p-4 flex gap-3 border-tag-yellow-bg">
      <AlertTriangle className="h-4 w-4 mt-0.5 text-tag-yellow-fg shrink-0" />
      <div className="text-[13px] text-ink-2 leading-relaxed">
        <p className="font-semibold text-ink">Фото пока хранятся на сервере</p>
        {storage.bot_configured ? (
          <ol className="mt-1 list-decimal pl-4">
            <li>Создайте закрытый канал в Telegram, например «Qoima · Отметки».</li>
            <li>
              Добавьте в него <span className="font-semibold">{bot}</span> администратором с правом
              публиковать сообщения.
            </li>
            <li>Бот сам подключит канал и напишет туда «Канал подключён». Фото с сервера переедут туда же.</li>
          </ol>
        ) : (
          <p className="mt-1">
            На сервере не задан токен Telegram-бота (TELEGRAM_BOT_TOKEN), поэтому отправлять фото в канал
            некому. Попросите того, кто настраивал сервер, добавить токен.
          </p>
        )}
      </div>
    </Panel>
  );
}
