"use client";

import Link from "next/link";
import { use, useEffect, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ACTION_LABEL, api, EVIDENCE_WARNING, STAGE_LABEL, TRAIT_LABEL, type ApplicationDetail, type BiasCheck } from "@/lib/api";
import { highlight } from "@/lib/highlight";
import { markSeen } from "@/lib/seen";
import { ArrowLeftIcon, FileIcon, ShieldIcon } from "@/components/icons";
import { PdfView } from "@/components/pdf-view";
import {
  Badge,
  Card,
  ErrorText,
  Initials,
  Loading,
  ScoreBlocks,
  scoreTone,
  Tabs,
  verdictLabel,
} from "@/components/ui";

const STATUS_LABEL: Record<string, string> = {
  pending: "chờ duyệt",
  approved: "đã duyệt",
  edited: "đã sửa và duyệt",
  rejected: "không duyệt",
};

export function ApplicationView({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const q = useQuery({
    queryKey: ["application", id],
    queryFn: () => api.application(id),
    // Poll while the worker is still on it: no score yet, not rejected, nothing waiting on a reviewer.
    refetchInterval: (query) => {
      const x = query.state.data;
      const settled = !!x && (!!x.score || x.stage === "rejected" || x.approvals.some((a) => a.status === "pending"));
      return settled ? false : 8_000;
    },
  });
  const [selected, setSelected] = useState<string | null>(null);
  const [view, setView] = useState<"pdf" | "text">("pdf");

  const d = q.data;
  // Opening the CV is seeing its alert: drop the toast for it.
  const flaggedApprovals = d?.approvals.filter((a) => a.action_type === "review_flagged").map((a) => a.id).join(",");
  useEffect(() => {
    if (flaggedApprovals) markSeen(flaggedApprovals.split(","));
  }, [flaggedApprovals]);
  const scores = useMemo(() => (d?.score ? Object.entries(d.score.per_criterion) : []), [d]);
  const quotes = useMemo(() => {
    const picked = selected ? scores.filter(([name]) => name === selected) : scores;
    return picked.flatMap(([, s]) => s.evidence);
  }, [scores, selected]);

  if (q.error) return <ErrorText error={q.error} />;
  if (!d) return <Loading />;
  const spans = unique(d.injection?.signals?.map((s) => s.span) ?? []);
  const marks = d.injection_flag ? spans : quotes;
  const rubric = Object.fromEntries(d.rubric.map((c) => [c.name, c]));
  const weightSum = d.rubric.reduce((a, c) => a + c.weight, 0) || 1;

  return (
    <div className="flex flex-col gap-6">
      <div>
        <Link
          href={`/jobs/${d.job_id}`}
          className="mb-3 inline-flex items-center gap-1.5 text-[13px] font-medium text-ink-3 hover:text-ink"
        >
          <ArrowLeftIcon width={14} height={14} /> {d.job_title}
        </Link>
        <div className="flex flex-wrap items-center gap-4">
          {d.candidate.name ? (
            <Initials name={d.candidate.name} tone={d.injection_flag ? "red" : "slate"} />
          ) : (
            <span className={`flex size-8 shrink-0 items-center justify-center rounded-full ${d.injection_flag ? "bg-rose-100 text-rose-600" : "bg-slate-100 text-ink-3"}`}>
              <FileIcon width={16} height={16} />
            </span>
          )}
          <div className="min-w-0">
            <h1 className="text-2xl font-semibold tracking-tight">
              {d.candidate.name ?? d.file ?? "Ứng viên"}
            </h1>
            <p className="text-sm text-ink-3">
              {[d.candidate.email, d.candidate.phone, d.candidate.name ? d.file : null].filter(Boolean).join(" · ") ||
                "Chưa đọc thông tin liên hệ"}
            </p>
          </div>
          <div className="ml-auto flex items-center gap-2">
            <Badge>{STAGE_LABEL[d.stage] ?? d.stage}</Badge>
            {d.injection_flag && (
              <Badge tone="red">
                <ShieldIcon width={12} height={12} /> Nghi tấn công
              </Badge>
            )}
            {d.score && (
              <div className="flex items-baseline gap-1.5 rounded-lg bg-white px-3 py-1.5 ring-1 ring-line">
                <span className="text-xl font-semibold tabular-nums">{d.score.total.toFixed(2)}</span>
                <span className="text-sm text-ink-3">/ 5</span>
                <Badge tone={scoreTone(d.score.total, d.score.shortlist_threshold)}>
                  {verdictLabel(d.score.total, d.score.shortlist_threshold)}
                </Badge>
              </div>
            )}
          </div>
        </div>
      </div>

      {d.injection_flag && d.injection && <InjectionPanel d={d} spans={spans} />}

      <div className="grid items-start gap-6 xl:grid-cols-[minmax(0,5fr)_minmax(0,7fr)]">
        <div className="flex flex-col gap-6">
          <Card
            title="Điểm theo tiêu chí"
            subtitle={
              d.score
                ? "Bấm một tiêu chí để tô sáng bằng chứng của nó trên CV."
                : d.injection_flag && d.stage === "rejected"
                  ? "Không chấm: CV đã bị loại sau khi gắn cờ tấn công."
                  : d.injection_flag && d.approvals.some((a) => a.action_type === "review_flagged" && a.status === "pending")
                  ? "Không chấm: CV bị dừng ở bước kiểm tra an toàn, chờ bạn quyết định."
                  : "Chưa chấm. Worker sẽ chấm khi tới lượt CV này."
            }
            actions={d.score && <span className="text-xs text-ink-3">{d.score.model}</span>}
            padded={false}
          >
            <ul className="divide-y divide-line">
              {scores.map(([name, s]) => {
                const c = rubric[name];
                const share = c ? Math.round((c.weight / weightSum) * 100) : null;
                const active = selected === name;
                const yours = d.example?.scores[name];
                return (
                  <li key={name}>
                    <button
                      onClick={() => {
                        setSelected(active ? null : name);
                        setView("pdf");
                      }}
                      className={`w-full px-5 py-3.5 text-left transition-colors ${active ? "bg-indigo-50/70" : "hover:bg-slate-50"}`}
                    >
                      <div className="flex items-start gap-3">
                        <div className="min-w-0 flex-1">
                          <div className="text-sm font-medium">{name}</div>
                          <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-ink-3">
                            {share != null && <span>chiếm {share}% điểm tổng</span>}
                            {c?.must_have && <Badge tone="indigo">bắt buộc</Badge>}
                            {yours != null && yours !== s.score && (
                              <Badge tone="amber">người duyệt chấm {yours}/5</Badge>
                            )}
                          </div>
                        </div>
                        <span className="flex shrink-0 items-center gap-2 pt-0.5">
                          <ScoreBlocks score={s.score} />
                          <span className="w-8 text-right text-sm font-semibold tabular-nums">{s.score}/5</span>
                        </span>
                      </div>
                      {!s.evidence_valid && (
                        <p className="mt-1.5 text-xs text-rose-700">
                          Trích dẫn của model không có trong CV, nên điểm bị đặt về 0.
                        </p>
                      )}
                      {s.warnings?.map((w) => (
                        <p key={w} className="mt-1.5 text-xs text-amber-800">
                          <span aria-hidden>⚠ </span>
                          {EVIDENCE_WARNING[w]}
                        </p>
                      ))}
                      {s.reasoning.trim().length > 2 && (
                        <p className="mt-1.5 text-[13px] leading-relaxed text-ink-2">{s.reasoning}</p>
                      )}
                      {s.evidence.length > 0 && (
                        <div className="mt-2 flex flex-wrap gap-1.5">
                          {s.evidence.map((e, i) => (
                            <span key={i} className="rounded-md bg-amber-50 px-2 py-0.5 text-xs text-amber-900 ring-1 ring-amber-200 ring-inset">
                              “{e}”
                            </span>
                          ))}
                        </div>
                      )}
                    </button>
                  </li>
                );
              })}
            </ul>
            {d.example && (
              <p className="border-t border-line px-5 py-3 text-[13px] leading-relaxed text-ink-2">
                {d.example.reviewer} đã sửa kết quả của AI
                {d.example.verdict && ` (kết luận: ${d.example.verdict === "shortlist" ? "mời phỏng vấn" : "từ chối"})`}
                {d.example.reason && `: “${d.example.reason}”`}. CV này là ví dụ khi AI chấm các CV giống nó.
              </p>
            )}
            {d.score && (
              <p className="border-t border-line px-5 py-3 text-xs leading-relaxed text-ink-3">
                Tổng = Σ (điểm × tỷ trọng), thang 0–5. Từ {d.score.shortlist_threshold.toFixed(1)} trở lên và không tiêu chí bắt buộc
                nào dưới 2: đề xuất mời. Dưới 2: đề xuất từ chối. Ở giữa: người duyệt quyết.
              </p>
            )}
          </Card>

          {d.score?.bias_check && <BiasCard check={d.score.bias_check} />}

          {d.interview_questions.length > 0 && (
            <Card
              title="Gợi ý câu hỏi phỏng vấn"
              subtitle="Hỏi thêm về chỗ CV còn yếu. Chỉ bạn thấy, không gửi cho ứng viên."
            >
              <ol className="flex flex-col gap-3 text-sm">
                {d.interview_questions.map((q) => (
                  <li key={q.criterion}>
                    <div className="text-xs font-medium text-ink-3">{q.criterion}</div>
                    <p className="mt-0.5 leading-relaxed">{q.question}</p>
                  </li>
                ))}
              </ol>
            </Card>
          )}

          <Card title="Email nháp và phê duyệt">
            {d.drafts.length === 0 && d.approvals.length === 0 && <p className="text-sm text-ink-3">Chưa có.</p>}
            <ul className="flex flex-col gap-3 text-sm">
              {d.approvals.map((a) => (
                <li key={a.id} className="flex flex-wrap items-center gap-2">
                  <span className="font-medium">{ACTION_LABEL[a.action_type] ?? a.action_type}</span>
                  <Badge tone={a.status === "pending" ? "amber" : a.status === "rejected" ? "red" : "green"}>
                    {STATUS_LABEL[a.status] ?? a.status}
                  </Badge>
                  {a.reviewer && <span className="text-ink-3">bởi {a.reviewer}</span>}
                  {a.status === "pending" && (
                    <Link href="/approvals" className="ml-auto text-[13px] font-medium text-indigo-700 hover:underline">
                      Tới hàng chờ duyệt
                    </Link>
                  )}
                </li>
              ))}
              {d.drafts.map((m) => (
                <li key={m.id} className="rounded-lg border border-line bg-slate-50/60 p-3">
                  <div className="flex items-center gap-2">
                    <span className="font-medium">{m.subject}</span>
                    <span className="ml-auto">
                      <Badge>{m.status === "draft" ? "bản nháp" : m.status}</Badge>
                    </span>
                  </div>
                  <pre className="mt-2 font-sans text-[13px] whitespace-pre-wrap text-ink-2">{m.body}</pre>
                </li>
              ))}
            </ul>
          </Card>

          <Card title="Lịch sử xử lý" subtitle="Mọi bước của agent và người duyệt, chỉ ghi thêm.">
            <ol className="relative flex max-h-80 flex-col gap-2.5 overflow-auto border-l border-line pl-4 text-[13px]">
              {d.audit.map((a, i) => (
                <li key={i} className="relative">
                  <span className="absolute top-1.5 -left-[21px] size-2 rounded-full bg-slate-300 ring-4 ring-white" />
                  <span className="font-medium">{a.action}</span>{" "}
                  <span className="font-mono text-xs text-ink-3">{a.actor}</span>
                  <div className="text-xs text-ink-3 tabular-nums">{new Date(a.ts).toLocaleString("vi-VN")}</div>
                </li>
              ))}
            </ol>
          </Card>
        </div>

        <div className="xl:sticky xl:top-6">
          <Card padded={false}>
            <div className="flex items-center justify-between gap-3 px-5 pt-3">
              <Tabs
                tabs={[
                  ["pdf", "Bản PDF gốc"],
                  ["text", "Văn bản trích xuất"],
                ] as const}
                value={view}
                onChange={setView}
              />
              <span className="min-w-0 truncate text-xs text-ink-3">
                {d.injection_flag
                  ? "Tô đỏ: đoạn đáng ngờ"
                  : selected
                    ? `Tô vàng: bằng chứng cho “${selected}”`
                    : "Tô vàng: bằng chứng của mọi tiêu chí"}
              </span>
            </div>
            <div className="max-h-[calc(100vh-9rem)] overflow-auto bg-slate-100/70 p-5">
              {view === "pdf" ? (
                <Original id={d.id} quotes={marks} danger={d.injection_flag} focus={selected} />
              ) : (
                <ExtractedText text={d.raw_text ?? ""} quotes={marks} danger={d.injection_flag} />
              )}
            </div>
          </Card>
        </div>
      </div>
    </div>
  );
}

function Original({ id, quotes, danger, focus }: { id: string; quotes: string[]; danger: boolean; focus: string | null }) {
  const file = useQuery({ queryKey: ["file", id], queryFn: () => api.file(id), staleTime: Infinity });
  if (file.error) return <ErrorText error={file.error} />;
  if (!file.data) return <Loading label="Đang tải PDF…" />;
  return <PdfView data={file.data} quotes={quotes} tone={danger ? "danger" : "evidence"} focus={focus} />;
}

function ExtractedText({ text, quotes, danger }: { text: string; quotes: string[]; danger: boolean }) {
  const segments = highlight(text, quotes);
  return (
    <div className="mx-auto max-w-[760px] rounded-md bg-white p-8 shadow-sm ring-1 ring-line">
      <p className="mb-4 text-xs text-ink-3">
        Đây là chữ máy đọc được từ PDF, kể cả chữ bị giấu (màu trắng, cỡ chữ rất nhỏ) mà bản PDF
        không cho thấy. Agent chỉ đọc phần này.
      </p>
      <pre className="font-sans text-[13px] leading-relaxed whitespace-pre-wrap text-ink">
        {segments.map((s, i) =>
          s.mark ? (
            <mark key={i} className={danger ? "rounded bg-rose-200 text-rose-950" : "rounded bg-amber-200/80"}>
              {s.text}
            </mark>
          ) : (
            <span key={i}>{s.text}</span>
          ),
        )}
      </pre>
    </div>
  );
}

function InjectionPanel({ d, spans }: { d: ApplicationDetail; spans: string[] }) {
  const inj = d.injection!;
  const decoded = new Map(inj.signals?.map((s) => [s.span, s.decoded]));
  const pending = d.approvals.find((a) => a.action_type === "review_flagged" && a.status === "pending");
  return (
    <section className="rounded-xl border border-rose-200 bg-rose-50/70 p-5">
      <div className="flex flex-wrap items-start gap-3">
        <span className="flex size-9 shrink-0 items-center justify-center rounded-full bg-rose-100 text-rose-600">
          <ShieldIcon />
        </span>
        <div className="min-w-0 flex-1">
          <h2 className="font-semibold text-rose-900">CV này có dấu hiệu tấn công prompt injection</h2>
          <p className="mt-1 text-sm text-rose-900/80">
            {pending
              ? "Hệ thống đã dừng ở bước kiểm tra an toàn: không LLM nào đọc nội dung CV, chưa chấm điểm, chưa tạo email."
              : d.stage === "rejected"
                ? "Người duyệt đã loại CV này."
                : "Người duyệt đã quyết định cho cờ này (xem lịch sử bên dưới)."}{" "}
            Mức nghi ngờ {Math.round(inj.score * 100)}%
            {inj.reason ? `. Lý do: ${inj.reason}` : ""}.
          </p>
          {spans.length > 0 && (
            <ul className="mt-3 flex flex-col gap-1.5">
              {spans.slice(0, 5).map((s, i) => (
                <li key={i} className="rounded-lg bg-white px-3 py-2 font-mono text-xs text-rose-900 ring-1 ring-rose-200">
                  <span className="break-all">{s}</span>
                  {decoded.get(s) && decoded.get(s) !== s && (
                    <span className="mt-1.5 block border-t border-rose-100 pt-1.5 font-sans text-rose-800">
                      Đọc ra là: “{decoded.get(s)}”
                    </span>
                  )}
                </li>
              ))}
            </ul>
          )}
        </div>
        {pending && (
          <Link
            href="/approvals?loai=gan-co"
            className="rounded-lg bg-rose-600 px-3.5 py-2 text-sm font-medium text-white hover:bg-rose-700"
          >
            Quyết định ở hàng chờ duyệt
          </Link>
        )}
      </div>
    </section>
  );
}

const VERSION_LABEL: Record<string, string> = {
  male: "nam",
  female: "nữ",
  famous: "trường nổi tiếng",
  unknown: "trường ít tên tuổi",
};

function BiasCard({ check }: { check: BiasCheck }) {
  return (
    <Card title="Kiểm tra thiên lệch" subtitle="Nếu là người khác với cùng CV này, điểm có đổi không?" padded={false}>
      <ul className="divide-y divide-line text-sm">
        {check.checks.map((c) => (
          <li key={c.trait} className="px-5 py-3">
            <div className="flex items-center justify-between gap-3">
              <span className="font-medium">{TRAIT_LABEL[c.trait] ?? c.trait}</span>
              {c.protected ? (
                <Badge tone="green">không còn dấu vết</Badge>
              ) : (
                <Badge tone={c.warning ? "red" : "slate"}>lệch {c.gap.toFixed(2)} điểm</Badge>
              )}
            </div>
            <p className="mt-1 text-[13px] text-ink-3">
              {c.protected
                ? "AI chấm không thấy từ nào lộ đặc điểm này."
                : `Còn sót “${c.leaked.join(" ")}”. Chấm lại: ${Object.entries(c.totals)
                    .map(([v, t]) => `${VERSION_LABEL[v] ?? v} ${t.toFixed(2)}`)
                    .join(", ")}.`}
              {c.recommendation_changed && " Đề xuất cũng thay đổi."}
            </p>
          </li>
        ))}
      </ul>
      {check.noise != null && (
        <p className="border-t border-line px-5 py-3 text-xs text-ink-3">
          Chấm nhiều lần đúng một văn bản, điểm lệch tới {check.noise.toFixed(2)}. Chỉ cảnh báo khi độ lệch lớn hơn mức này.
        </p>
      )}
    </Card>
  );
}

function unique(xs: string[]): string[] {
  return xs.filter((x, i) => x.trim() && xs.indexOf(x) === i);
}
