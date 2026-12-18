"use client";

import { Users } from "lucide-react";
import { Avatar } from "@/components/ui/avatar";
import { Badge } from "@/components/ui/badge";
import { Panel, PanelHeader, PanelTitle } from "@/components/ui/card";
import {
  ATTENDANCE_STATUS_META,
  formatAttendanceTime,
  formatHours,
} from "@/lib/attendance-meta";
import type { AttendanceTeamMember } from "@/lib/types";
import { cn } from "@/lib/utils";
import { CaptureThumb } from "./capture-thumb";
import { ExpandableText } from "./journal";

/** Who came, when, and what they did — for the whole team, today. */
export function TeamToday({ team }: { team: AttendanceTeamMember[] }) {
  const sorted = [...team].sort(byArrival);
  const checkedIn = team.filter((m) => m.record?.check_in_at).length;
  const late = team.filter((m) => m.record?.status === "late").length;
  const absent = team.filter(
    (m) => m.record && !m.record.check_in_at
  ).length;
  const missing = team.filter((m) => !m.record).length;

  return (
    <Panel className="mt-6">
      <PanelHeader>
        <PanelTitle>
          <span className="flex items-center gap-2">
            <Users className="h-4 w-4 text-ink-3" />
            Команда сегодня
          </span>
        </PanelTitle>
        <span className="text-[12px] text-ink-3 tabular-nums">
          отметились {checkedIn} из {team.length}
          {late > 0 && ` · опоздали ${late}`}
          {absent > 0 && ` · отсутствуют ${absent}`}
          {missing > 0 && ` · ещё нет ${missing}`}
        </span>
      </PanelHeader>
      <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-3 p-4">
        {sorted.map((member) => (
          <MemberCard key={member.user} member={member} />
        ))}
        {team.length === 0 && (
          <p className="p-2 text-[13px] text-ink-4">Сотрудников пока нет.</p>
        )}
      </div>
    </Panel>
  );
}

function MemberCard({ member }: { member: AttendanceTeamMember }) {
  const r = member.record;
  const meta = r ? ATTENDANCE_STATUS_META[r.status] : null;
  const caption = `${member.user_name} · сегодня`;

  return (
    <div
      className={cn(
        "rounded-lg border p-4 flex flex-col gap-3",
        r ? "bg-canvas border-hairline" : "bg-surface border-dashed border-hairline-strong"
      )}
    >
      <div className="flex items-start gap-3">
        <Avatar name={member.user_name} size={36} className={cn(!r && "opacity-60")} />
        <div className="flex-1 min-w-0">
          <div className="flex items-center justify-between gap-2">
            <span className="text-[14px] font-medium text-ink truncate">
              {member.user_name}
            </span>
            {meta ? (
              <Badge tone={meta.tone}>{meta.label}</Badge>
            ) : (
              <Badge tone="outline">Не отметился</Badge>
            )}
          </div>
          <div className="text-[12px] text-ink-3 truncate">
            {member.position || "Сотрудник"}
          </div>
        </div>
      </div>

      {r?.check_in_at ? (
        <div className="flex items-center gap-3">
          <div className="flex gap-1.5">
            <CaptureThumb recordId={r.id} kind="photo" available={r.has_photo} caption={caption} size="md" />
            <CaptureThumb recordId={r.id} kind="screenshot" available={r.has_screenshot} caption={caption} size="md" />
          </div>
          <div className="text-[13px] leading-tight tabular-nums">
            <div className="text-ink">
              {formatAttendanceTime(r.check_in_at)}
              <span className="text-ink-4"> → </span>
              {r.is_open ? (
                <span className="text-tag-green-fg">на работе</span>
              ) : (
                formatAttendanceTime(r.check_out_at)
              )}
            </div>
            {r.worked_hours !== null && (
              <div className="text-ink-3 mt-0.5">{formatHours(r.worked_hours)}</div>
            )}
          </div>
        </div>
      ) : null}

      {r ? (
        r.work_summary || r.comment ? (
          <ExpandableText text={r.work_summary || r.comment} lines={3} />
        ) : r.is_open ? (
          <p className="text-[12px] text-ink-4">Отчёт появится, когда отметит уход.</p>
        ) : null
      ) : (
        <p className="text-[12px] text-ink-4">Ещё не отметился сегодня.</p>
      )}
    </div>
  );
}

/** Checked-in first (earliest arrival first), then absences, then nobody yet. */
function byArrival(a: AttendanceTeamMember, b: AttendanceTeamMember) {
  const rank = (m: AttendanceTeamMember) =>
    m.record?.check_in_at ? 0 : m.record ? 1 : 2;
  const diff = rank(a) - rank(b);
  if (diff !== 0) return diff;
  const at = a.record?.check_in_at ?? "";
  const bt = b.record?.check_in_at ?? "";
  if (at !== bt) return at.localeCompare(bt);
  return a.user_name.localeCompare(b.user_name, "ru");
}
