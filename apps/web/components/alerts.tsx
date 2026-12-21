"use client";

import Link from "next/link";
import { markSeen, useSeen } from "@/lib/seen";
import { usePendingApprovals } from "./nav";
import { ShieldIcon, XIcon } from "./icons";

const MAX_TOASTS = 3;

/** A toast for every CV the guard flags as an attack, as soon as the worker reaches it. */
export function Alerts() {
  const pending = usePendingApprovals();
  const seen = useSeen();
  const fresh = seen
    ? (pending.data ?? []).filter((a) => a.action_type === "review_flagged" && !seen.has(a.id))
    : [];

  if (!fresh.length) return null;
  const shown = fresh.slice(0, MAX_TOASTS);
  return (
    <div className="fixed top-4 right-4 z-50 flex w-96 flex-col gap-2" aria-live="assertive">
      {shown.map((a) => (
        <div
          key={a.id}
          role="alert"
          className="animate-toast-in flex gap-3 rounded-xl border border-rose-200 bg-white p-4 shadow-lg"
        >
          <span className="flex size-9 shrink-0 items-center justify-center rounded-full bg-rose-100 text-rose-600">
            <ShieldIcon />
          </span>
          <div className="min-w-0 flex-1">
            <p className="text-sm font-semibold text-ink">CV nghi tấn công prompt injection</p>
            <p className="mt-0.5 truncate text-sm text-ink-2">
              {a.candidate_name ?? a.file ?? "Ứng viên chưa rõ tên"}
              {a.job_title ? ` · ${a.job_title}` : ""}
            </p>
            {a.payload.injection?.reason && (
              <p className="mt-1 line-clamp-2 text-xs text-ink-3">{a.payload.injection.reason}</p>
            )}
            <p className="mt-1 text-xs text-ink-3">
              Hệ thống đã dừng xử lý CV này, chưa có LLM nào đọc nội dung của nó.
            </p>
            <div className="mt-2.5 flex gap-2">
              <Link
                href={`/applications/${a.application_id}`}
                onClick={() => markSeen([a.id])}
                className="rounded-lg bg-rose-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-rose-700"
              >
                Xem CV
              </Link>
              <button
                onClick={() => markSeen([a.id])}
                className="rounded-lg px-3 py-1.5 text-xs font-medium text-ink-2 hover:bg-slate-100"
              >
                Để sau
              </button>
            </div>
          </div>
          <button
            onClick={() => markSeen([a.id])}
            className="self-start text-ink-3 hover:text-ink"
            aria-label="Đóng cảnh báo"
          >
            <XIcon width={16} height={16} />
          </button>
        </div>
      ))}
      {fresh.length > MAX_TOASTS && (
        <button
          onClick={() => markSeen(fresh.map((a) => a.id))}
          className="self-end rounded-lg bg-white px-3 py-1.5 text-xs font-medium text-ink-2 shadow ring-1 ring-line hover:bg-slate-50"
        >
          và {fresh.length - MAX_TOASTS} cảnh báo khác · đóng tất cả
        </button>
      )}
    </div>
  );
}
