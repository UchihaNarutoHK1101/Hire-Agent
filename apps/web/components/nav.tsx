"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { useHydrated } from "@/lib/hydrated";
import { setReviewer, useReviewer } from "@/lib/reviewer";
import { BriefcaseIcon, ChartIcon, InboxIcon, SearchIcon, ShieldIcon, UserIcon } from "./icons";

export function usePendingApprovals() {
  // Shared with the approvals page and the alert toasts (same key, one request).
  return useQuery({
    queryKey: ["approvals", "pending"],
    queryFn: () => api.approvals("pending"),
    refetchInterval: 5_000,
  });
}

export function Sidebar() {
  const path = usePathname();
  const reviewer = useReviewer();
  const pending = usePendingApprovals();
  const hydrated = useHydrated();
  const data = hydrated ? (pending.data ?? []) : [];
  const flagged = data.filter((a) => a.action_type === "review_flagged").length;
  const links = [
    { href: "/jobs", label: "Vị trí tuyển", icon: BriefcaseIcon, count: 0 },
    { href: "/approvals", label: "Hàng chờ duyệt", icon: InboxIcon, count: data.length },
    { href: "/search", label: "Tìm ứng viên", icon: SearchIcon, count: 0 },
    { href: "/metrics", label: "Số liệu", icon: ChartIcon, count: 0 },
  ];
  return (
    <aside className="sticky top-0 flex h-screen w-60 shrink-0 flex-col border-r border-line bg-white">
      <Link href="/jobs" className="flex items-center gap-2.5 px-5 pt-5 pb-6">
        <span className="flex size-8 items-center justify-center rounded-lg bg-indigo-600 text-sm font-bold text-white">
          H
        </span>
        <span className="text-[15px] font-semibold tracking-tight">HireAgent</span>
      </Link>
      <nav className="flex flex-col gap-0.5 px-3">
        {links.map(({ href, label, icon: Icon, count }) => {
          const active = path.startsWith(href) || (href === "/jobs" && path.startsWith("/applications"));
          return (
            <Link
              key={href}
              href={href}
              className={`flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm font-medium transition-colors ${
                active ? "bg-indigo-50 text-indigo-700" : "text-ink-2 hover:bg-slate-50 hover:text-ink"
              }`}
            >
              <Icon className={active ? "text-indigo-600" : "text-ink-3"} />
              {label}
              {count > 0 && (
                <span className="ml-auto rounded-full bg-slate-100 px-2 py-0.5 text-xs font-semibold text-ink-2 tabular-nums">
                  {count}
                </span>
              )}
            </Link>
          );
        })}
      </nav>

      {flagged > 0 && (
        <Link
          href="/approvals?loai=gan-co"
          className="mx-3 mt-4 flex items-start gap-2.5 rounded-lg bg-rose-50 px-3 py-2.5 text-sm text-rose-800 ring-1 ring-rose-200 ring-inset hover:bg-rose-100"
        >
          <ShieldIcon className="mt-0.5 shrink-0 text-rose-600" />
          <span>
            <b className="font-semibold">{flagged} CV nghi tấn công</b>
            <span className="block text-xs text-rose-700">đang chờ bạn xem</span>
          </span>
        </Link>
      )}

      <label className="mt-auto flex flex-col gap-1.5 border-t border-line px-5 py-4">
        <span className="flex items-center gap-1.5 text-xs font-medium text-ink-3">
          <UserIcon width={14} height={14} /> Người duyệt
        </span>
        <input
          value={reviewer}
          onChange={(e) => setReviewer(e.target.value)}
          placeholder="Nhập tên của bạn"
          className="w-full rounded-lg border border-line px-2.5 py-1.5 text-sm text-ink placeholder:text-ink-3 focus:border-indigo-400 focus:outline-none focus:ring-2 focus:ring-indigo-100"
        />
      </label>
    </aside>
  );
}
