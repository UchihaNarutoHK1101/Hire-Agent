"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, STAGE_LABEL, type ApplicationRow, type Job } from "@/lib/api";
import { FileIcon, PlayIcon, ShieldIcon, UploadIcon } from "@/components/icons";
import { Badge, Button, ErrorText, Initials, Spinner, scoreTone, verdictLabel } from "@/components/ui";
import { useLlmDown } from "@/components/llm-status";

const COLUMNS: { key: string; label: string; dot: string }[] = [
  { key: "flagged", label: "Nghi tấn công", dot: "bg-critical" },
  { key: "new", label: STAGE_LABEL.new, dot: "bg-slate-400" },
  { key: "parsed", label: STAGE_LABEL.parsed, dot: "bg-sky-400" },
  { key: "scored", label: STAGE_LABEL.scored, dot: "bg-warning" },
  { key: "shortlisted", label: STAGE_LABEL.shortlisted, dot: "bg-good" },
  { key: "scheduled", label: STAGE_LABEL.scheduled, dot: "bg-indigo-500" },
  { key: "rejected", label: STAGE_LABEL.rejected, dot: "bg-slate-300" },
  { key: "hired", label: STAGE_LABEL.hired, dot: "bg-emerald-700" },
];

/** A flagged CV sits in its own column only while it waits for the reviewer. One the
 * reviewer threw out before it was moved to "rejected" (stage still "new", nothing pending,
 * nothing left to run) is shown as rejected. */
function column(a: ApplicationRow, unfinished: Set<string>): string {
  if (a.pending_action === "review_flagged") return "flagged";
  if (a.injection_flag && a.stage === "new" && !a.pending_action && !unfinished.has(a.id)) return "rejected";
  return a.stage;
}

export function Pipeline({ job, openRubric }: { job: Job; openRubric: () => void }) {
  const qc = useQueryClient();
  const queue = useQuery({
    queryKey: ["queue", job.id],
    queryFn: () => api.queue(job.id),
    refetchInterval: (q) => (q.state.data?.queued ? 3_000 : 10_000),
  });
  const busy = (queue.data?.queued ?? 0) > 0;
  const apps = useQuery({
    queryKey: ["applications", job.id],
    queryFn: () => api.applications(job.id),
    refetchInterval: busy ? 4_000 : 15_000,
  });
  const [dragging, setDragging] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["applications", job.id] });
    qc.invalidateQueries({ queryKey: ["queue", job.id] });
  };
  const upload = useMutation({ mutationFn: (files: File[]) => api.upload(job.id, files), onSuccess: refresh });
  const screenPending = useMutation({
    mutationFn: () => api.screenPending(job.id),
    onSuccess: (r) => {
      setNotice(r.queued ? null : "Các CV chưa chấm đều đã ở trong hàng đợi.");
      refresh();
    },
  });
  const hasRubric = job.rubric.length > 0;
  const llmDown = useLlmDown();
  const onFiles = (list: FileList | null | undefined) => {
    const all = Array.from(list ?? []);
    const files = all.filter((f) => f.type === "application/pdf" || f.name.toLowerCase().endsWith(".pdf"));
    if (!hasRubric) setNotice("Vị trí này chưa có rubric. Mở tab Rubric chấm điểm để tạo trước.");
    else if (!all.length) setNotice("Trình duyệt không nhận được file nào. Thử bấm Chọn file PDF.");
    else if (!files.length) setNotice(`Chỉ nhận file PDF (vừa thả: ${all.map((f) => f.name).join(", ")}).`);
    else {
      setNotice(null);
      upload.mutate(files);
    }
  };

  // A file dropped outside the drop area would make the browser open it and leave the page.
  useEffect(() => {
    const stop = (e: DragEvent) => {
      if (e.dataTransfer?.types.includes("Files")) e.preventDefault();
    };
    window.addEventListener("dragover", stop);
    window.addEventListener("drop", stop);
    return () => {
      window.removeEventListener("dragover", stop);
      window.removeEventListener("drop", stop);
    };
  }, []);

  const dragProps = {
    onDragEnter: (e: React.DragEvent) => {
      e.preventDefault();
      setDragging(true);
    },
    onDragOver: (e: React.DragEvent) => {
      e.preventDefault();
      e.dataTransfer.dropEffect = "copy";
      setDragging(true);
    },
    onDragLeave: (e: React.DragEvent) => {
      if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setDragging(false);
    },
    onDrop: (e: React.DragEvent) => {
      e.preventDefault();
      setDragging(false);
      onFiles(e.dataTransfer.files);
    },
  };

  const rows = apps.data ?? [];
  const inQueue = new Set(queue.data?.queued_ids ?? []);
  const notQueued = new Set(queue.data?.waiting_ids ?? []);
  const unfinished = new Set([...inQueue, ...notQueued]);
  const flagged = rows.filter((a) => column(a, unfinished) === "flagged");
  const waiting = queue.data?.waiting ?? 0;

  return (
    <div className="flex flex-col gap-5" {...dragProps}>
      {!hasRubric && (
        <div className="flex items-center justify-between gap-3 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">
          Vị trí này chưa có rubric nên chưa chấm được CV.
          <Button size="sm" onClick={openRubric}>
            Tạo rubric
          </Button>
        </div>
      )}

      <div className="grid gap-4 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
        <label
          className={`flex cursor-pointer items-center gap-4 rounded-xl border-2 border-dashed px-5 py-4 transition-colors ${
            dragging ? "border-indigo-500 bg-indigo-50" : "border-slate-300 bg-white hover:border-indigo-300"
          }`}
        >
          <span className="flex size-10 shrink-0 items-center justify-center rounded-full bg-indigo-50 text-indigo-600">
            <UploadIcon />
          </span>
          <span className="min-w-0 flex-1">
            <span className="block text-sm font-semibold">Kéo thả CV vào đây, hoặc bấm để chọn file</span>
            <span className="block text-[13px] text-ink-3">PDF, tối đa 50 file, mỗi file 5 MB</span>
          </span>
          <span className="rounded-lg border border-line bg-white px-3 py-1.5 text-sm font-medium shadow-sm">Chọn file PDF</span>
          <input
            type="file"
            accept="application/pdf,.pdf"
            multiple
            className="hidden"
            onChange={(e) => {
              onFiles(e.target.files);
              e.target.value = "";
            }}
          />
        </label>

        <div className="flex items-center gap-4 rounded-xl border border-line bg-white px-5 py-4 shadow-card">
          {busy ? (
            <>
              <span className="flex size-10 shrink-0 items-center justify-center rounded-full bg-sky-50 text-sky-600">
                <Spinner className="size-4" />
              </span>
              <span className="min-w-0 flex-1 text-sm">
                <b className="font-semibold">
                  {[
                    queue.data!.running ? `Đang chấm ${queue.data!.running} CV` : "",
                    queue.data!.queued > queue.data!.running ? `${queue.data!.queued - queue.data!.running} CV xếp hàng` : "",
                  ]
                    .filter(Boolean)
                    .join(", ")}
                </b>
                <span className="block text-[13px] text-ink-3">
                  Thẻ tự cập nhật. Mỗi CV mất khoảng 30 giây đến vài phút tuỳ máy.
                </span>
              </span>
            </>
          ) : (
            <span className="min-w-0 flex-1 text-sm">
              <b className="font-semibold">{waiting ? `${waiting} CV chưa chấm` : "Không còn CV nào chờ chấm"}</b>
              <span className="block text-[13px] text-ink-3">
                {waiting
                  ? "CV đã có trong hệ thống hoặc lần chấm trước bị lỗi giữa chừng."
                  : "CV mới tải lên sẽ được chấm tự động."}
              </span>
            </span>
          )}
          {waiting > 0 && hasRubric && (
            <Button
              onClick={() => screenPending.mutate()}
              disabled={screenPending.isPending || llmDown}
              title={llmDown ? "Cần mở Ollama trước" : undefined}
            >
              <PlayIcon width={14} height={14} /> Chấm {waiting} CV
            </Button>
          )}
        </div>
      </div>

      {notice && <p className="rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-900 ring-1 ring-amber-200 ring-inset">{notice}</p>}
      {upload.isPending && <p className="flex items-center gap-2 text-sm text-ink-3"><Spinner /> Đang tải lên…</p>}
      {upload.data && !upload.isPending && (
        <p className="rounded-lg bg-emerald-50 px-3 py-2 text-sm text-emerald-800 ring-1 ring-emerald-200 ring-inset">
          Đã xếp hàng {upload.data.queued.length} CV
          {upload.data.duplicates ? `, bỏ qua ${upload.data.duplicates} CV trùng` : ""}. Thẻ ứng viên hiện ra khi worker bắt đầu chấm.
        </p>
      )}
      <ErrorText error={upload.error ?? screenPending.error ?? apps.error ?? queue.error} />

      {flagged.length > 0 && (
        <Link
          href="/approvals?loai=gan-co"
          className="flex items-center gap-3 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-900 hover:bg-rose-100"
        >
          <ShieldIcon className="shrink-0 text-rose-600" />
          <span>
            <b className="font-semibold">{flagged.length} CV có dấu hiệu tấn công prompt injection.</b> Hệ thống đã
            dừng xử lý các CV này và chờ bạn quyết định.
          </span>
          <span className="ml-auto shrink-0 font-medium">Xem ngay</span>
        </Link>
      )}

      <div className="-mx-1 overflow-x-auto pb-2">
        <div className="flex gap-3 px-1">
          {COLUMNS.map(({ key, label, dot }) => {
            const items = rows
              .filter((a) => column(a, unfinished) === key)
              .sort((a, b) => (b.total ?? -1) - (a.total ?? -1));
            if (key === "flagged" && !items.length) return null;
            return (
              <section key={key} className="flex w-56 shrink-0 flex-col rounded-xl bg-slate-100/80 p-2">
                <h3 className="flex items-center gap-2 px-2 pt-1 pb-2 text-[13px] font-semibold text-ink-2">
                  <span className={`size-2 rounded-full ${dot}`} />
                  {label}
                  <span className="ml-auto rounded-full bg-white px-1.5 text-xs text-ink-3 tabular-nums">{items.length}</span>
                </h3>
                <ul className="flex flex-col gap-2">
                  {items.map((a) => (
                    <li key={a.id}>
                      <AppCard a={a} queued={inQueue.has(a.id)} waiting={notQueued.has(a.id)} />
                    </li>
                  ))}
                  {!items.length && <li className="px-2 py-3 text-center text-xs text-ink-3">Trống</li>}
                </ul>
              </section>
            );
          })}
        </div>
      </div>
    </div>
  );
}

function AppCard({ a, queued, waiting }: { a: ApplicationRow; queued: boolean; waiting: boolean }) {
  const flagged = a.pending_action === "review_flagged";
  return (
    <Link
      href={`/applications/${a.id}`}
      className={`block rounded-lg border bg-white p-3 shadow-card transition hover:shadow-md ${
        flagged ? "border-rose-300" : "border-transparent hover:border-indigo-200"
      }`}
    >
      <div className="flex items-center gap-2.5">
        {a.name ? (
          <Initials name={a.name} tone={flagged ? "red" : "slate"} />
        ) : (
          <span className={`flex size-8 shrink-0 items-center justify-center rounded-full ${flagged ? "bg-rose-100 text-rose-600" : "bg-slate-100 text-ink-3"}`}>
            <FileIcon width={16} height={16} />
          </span>
        )}
        <div className="min-w-0">
          <div className="truncate text-sm font-medium">{a.name ?? a.file ?? "CV"}</div>
          <div className="truncate text-xs text-ink-3">{a.name ? a.file : "chưa đọc tên"}</div>
        </div>
      </div>
      <div className="mt-2.5 flex flex-wrap items-center gap-1.5">
        {a.total != null && (
          <Badge tone={scoreTone(a.total, a.shortlist_threshold ?? undefined)}>
            <span className="tabular-nums">{a.total.toFixed(2)}</span> · {verdictLabel(a.total, a.shortlist_threshold ?? undefined)}
          </Badge>
        )}
        {flagged && (
          <Badge tone="red">
            <ShieldIcon width={12} height={12} /> nghi tấn công
          </Badge>
        )}
        {a.injection_flag && !flagged && (
          <Badge>
            <ShieldIcon width={12} height={12} /> đã gắn cờ
          </Badge>
        )}
        {queued && (
          <Badge tone="blue">
            <Spinner className="size-2.5" /> đang chấm
          </Badge>
        )}
        {a.pending_action === "confirm_slot" && <Badge tone="blue">chờ ứng viên chọn giờ</Badge>}
        {a.pending_action === "send_confirmation" && <Badge tone="amber">chờ duyệt thư xác nhận</Badge>}
        {!queued && waiting && <Badge tone="amber">{a.total != null ? "dừng giữa chừng" : "chờ chấm"}</Badge>}
      </div>
    </Link>
  );
}
