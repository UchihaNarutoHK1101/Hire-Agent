"use client";

import { useQuery } from "@tanstack/react-query";
import { api, STAGE_LABEL, STAGES } from "@/lib/api";
import { Card, ErrorText, Loading, PageHeader } from "@/components/ui";

const APPROVAL_LABEL: Record<string, string> = {
  pending: "Đang chờ",
  approved: "Đã duyệt",
  edited: "Sửa rồi duyệt",
  rejected: "Đã huỷ",
};

function Stat({ label, value, note }: { label: string; value: string; note?: string }) {
  return (
    <div className="rounded-xl border border-line bg-white p-5 shadow-card">
      <div className="text-[13px] font-medium text-ink-3">{label}</div>
      <div className="mt-2 text-3xl font-semibold tracking-tight tabular-nums">{value}</div>
      {note && <div className="mt-1 text-xs text-ink-3">{note}</div>}
    </div>
  );
}

/** One series (applications per stage): one colour, value labels at the bar ends. */
function StageBars({ counts }: { counts: Record<string, number> }) {
  const max = Math.max(1, ...STAGES.map((s) => counts[s] ?? 0));
  return (
    <ul className="flex flex-col gap-2.5">
      {STAGES.map((s) => {
        const n = counts[s] ?? 0;
        return (
          <li
            key={s}
            className="group grid grid-cols-[8rem_1fr] items-center gap-3 text-sm"
            title={`${STAGE_LABEL[s]}: ${n} hồ sơ`}
          >
            <span className="text-ink-2">{STAGE_LABEL[s]}</span>
            <div className="flex items-center gap-2">
              <div
                className="h-5 rounded-r-[4px] bg-[#257de0] transition-opacity group-hover:opacity-80"
                style={{ width: `${(n / max) * 85}%`, minWidth: n ? 4 : 0 }}
              />
              <span className="text-xs font-medium text-ink-2 tabular-nums">{n}</span>
            </div>
          </li>
        );
      })}
    </ul>
  );
}

export default function MetricsPage() {
  const q = useQuery({ queryKey: ["metrics"], queryFn: api.metrics, refetchInterval: 15_000 });
  const m = q.data;
  return (
    <>
      <PageHeader title="Số liệu" eyebrow="Tổng quan" />
      <ErrorText error={q.error} />
      {q.isPending && <Loading />}
      {m && (
        <div className="flex flex-col gap-6">
          <div className="grid grid-cols-2 gap-4 lg:grid-cols-3 xl:grid-cols-6">
            <Stat label="Vị trí đang tuyển" value={String(m.jobs)} />
            <Stat label="Hồ sơ" value={String(m.applications)} />
            <Stat label="Điểm trung bình" value={m.avg_score != null ? m.avg_score.toFixed(2) : "–"} note="thang 0–5" />
            <Stat label="CV nghi tấn công" value={String(m.injection_flagged)} note="bị dừng trước khi LLM đọc" />
            <Stat
              label="Cảnh báo thiên lệch"
              value={String(m.bias.warnings)}
              note={`${m.bias.protected}/${m.bias.checked} CV không còn dấu vết danh tính`}
            />
            <Stat
              label="Email bị sửa khi duyệt"
              value={m.edit_rate != null ? `${Math.round(m.edit_rate * 100)}%` : "–"}
              note="trên số email đã duyệt"
            />
          </div>
          <div className="grid gap-6 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
            <Card title="Hồ sơ theo giai đoạn">
              <StageBars counts={m.by_stage} />
            </Card>
            <Card title="Phê duyệt">
              {Object.keys(m.approvals).length === 0 ? (
                <p className="text-sm text-ink-3">Chưa có.</p>
              ) : (
                <dl className="flex flex-col divide-y divide-line text-sm">
                  {Object.entries(m.approvals).map(([k, v]) => (
                    <div key={k} className="flex items-center justify-between py-2">
                      <dt className="text-ink-2">{APPROVAL_LABEL[k] ?? k}</dt>
                      <dd className="font-semibold tabular-nums">{v}</dd>
                    </div>
                  ))}
                </dl>
              )}
            </Card>
          </div>
          <p className="text-xs text-ink-3">
            Độ trễ và chi phí LLM theo từng model nằm trong báo cáo eval (evals/reports), không đo ở đây.
          </p>
        </div>
      )}
    </>
  );
}
