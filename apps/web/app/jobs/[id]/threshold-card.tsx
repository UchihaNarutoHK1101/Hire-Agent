"use client";

import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, type Calibration, type Job } from "@/lib/api";
import { useReviewer } from "@/lib/reviewer";
import { Badge, Button, Card, ErrorText, Loading, scoreTone } from "@/components/ui";

export function ThresholdCard({ job }: { job: Job }) {
  const qc = useQueryClient();
  const editor = useReviewer() || "user";
  const key = ["threshold", job.id];
  const q = useQuery({ queryKey: key, queryFn: () => api.threshold(job.id) });
  const label = useMutation({
    mutationFn: ({ id, interview }: { id: string; interview: boolean | null }) =>
      api.saveLabel(job.id, id, interview, editor),
    onSuccess: (c) => qc.setQueryData(key, c),
  });
  const save = useMutation({
    mutationFn: (value: number | null) => api.saveThreshold(job.id, value, editor),
    onSuccess: (c) => {
      qc.setQueryData(key, c);
      qc.invalidateQueries({ queryKey: ["job", job.id] });
    },
  });

  return (
    <Card
      title="Chỉnh mức điểm qua vòng"
      subtitle={`Đánh dấu 5 đến 10 CV đã chấm, hệ thống tìm mức điểm khớp với bạn nhất. Đang dùng ${(q.data?.threshold ?? job.shortlist_threshold).toFixed(1)}.`}
    >
      <ErrorText error={q.error ?? label.error ?? save.error} />
      {q.isPending && <Loading />}
      {q.data && q.data.cvs.length === 0 && (
        <p className="text-sm text-ink-3">Chưa có CV nào được chấm bằng rubric hiện tại.</p>
      )}
      {q.data && q.data.cvs.length > 0 && (
        <div className="grid items-start gap-6 xl:grid-cols-2">
          <Labels c={q.data} busy={label.isPending} onLabel={(id, interview) => label.mutate({ id, interview })} />
          <div className="flex flex-col gap-4">
            <Result c={q.data} busy={save.isPending || label.isPending} onSave={(v) => save.mutate(v)} />
            <Levels c={q.data} />
          </div>
        </div>
      )}
      {q.data && q.data.outdated > 0 && (
        <p className="mt-3 text-[13px] text-ink-3">
          Không tính {q.data.outdated} CV đã chấm bằng bộ tiêu chí cũ.
        </p>
      )}
    </Card>
  );
}

function Labels({
  c,
  busy,
  onLabel,
}: {
  c: Calibration;
  busy: boolean;
  onLabel: (id: string, interview: boolean | null) => void;
}) {
  return (
    <div>
      <p className="mb-2 text-[13px] text-ink-3">
        Theo bạn, CV này có nên phỏng vấn không? Điểm của AI hiện ra sau khi bạn chọn. Bấm lại để bỏ chọn.
      </p>
      <ul className="max-h-[28rem] divide-y divide-line overflow-auto rounded-lg border border-line text-sm">
        {c.cvs.map((cv) => (
          <li key={cv.application_id} className="flex flex-wrap items-center gap-2 px-3 py-2">
            <Link href={`/applications/${cv.application_id}`} className="min-w-0 flex-1 truncate font-medium hover:text-indigo-700">
              {cv.name ?? cv.file ?? "CV"}
            </Link>
            {cv.label != null && cv.weak_must && <Badge>thiếu bắt buộc</Badge>}
            {cv.label != null && <Badge tone={scoreTone(cv.total, c.threshold)}>{cv.total.toFixed(2)}</Badge>}
            {([true, false] as const).map((value) => (
              <button
                key={String(value)}
                disabled={busy}
                aria-pressed={cv.label === value}
                onClick={() => onLabel(cv.application_id, cv.label === value ? null : value)}
                className={`rounded-lg px-2.5 py-1 text-[13px] font-medium ring-1 ring-inset ${
                  cv.label === value
                    ? "bg-indigo-600 text-white ring-indigo-600"
                    : "bg-white text-ink-2 ring-line hover:bg-slate-50"
                }`}
              >
                {value ? "Nên phỏng vấn" : "Không"}
              </button>
            ))}
          </li>
        ))}
      </ul>
    </div>
  );
}

function Result({ c, busy, onSave }: { c: Calibration; busy: boolean; onSave: (value: number | null) => void }) {
  const of = (n: number) => `${n}/${c.labelled}`;
  return (
    <div className="rounded-lg bg-slate-50 p-3 text-sm ring-1 ring-line">
      {c.suggested == null ? (
        <p className="text-ink-2">
          Đã đánh dấu {c.labelled} CV. Cần ít nhất {c.min_labels} CV, có cả hai loại, để tìm mức điểm.
        </p>
      ) : (
        <>
          <p>
            Mức <b>{c.suggested.toFixed(1)}</b> khớp {of(c.matched_suggested!)} nhãn của bạn; mức mặc định{" "}
            {c.default.toFixed(1)} khớp {of(c.matched_default)}.
          </p>
          <p className="mt-1 text-[13px] text-ink-3">
            Thử đoán từng CV khi không dùng nhãn của chính nó: đúng {of(c.matched_unseen!)}. Số này gần với CV mới hơn.
          </p>
        </>
      )}
      <div className="mt-3 flex flex-wrap gap-2 empty:hidden">
        {c.suggested != null && c.suggested !== c.threshold && (
          <Button size="sm" disabled={busy} onClick={() => onSave(c.suggested)}>
            Dùng mức {c.suggested.toFixed(1)}
          </Button>
        )}
        {c.threshold !== c.default && c.suggested !== c.default && (
          <Button size="sm" variant="secondary" disabled={busy} onClick={() => onSave(null)}>
            Về mặc định {c.default.toFixed(1)}
          </Button>
        )}
      </div>
      <p className="mt-2 text-xs text-ink-3">Mức mới áp dụng cho CV chấm sau này. CV đã chấm giữ kết luận cũ.</p>
    </div>
  );
}

function Levels({ c }: { c: Calibration }) {
  return (
    <div className="max-h-80 overflow-auto rounded-lg border border-line">
      <table className="w-full text-sm tabular-nums">
        <thead className="sticky top-0 bg-slate-50 text-left text-xs text-ink-3">
          <tr>
            <th className="px-3 py-2 font-medium">Mức điểm</th>
            <th className="px-3 py-2 font-medium">CV qua (trên {c.cvs.length})</th>
            <th className="px-3 py-2 font-medium">Nhãn khớp (trên {c.labelled})</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-line">
          {c.levels.map((l) => (
            <tr key={l.threshold} className={l.threshold === c.suggested ? "bg-indigo-50" : ""}>
              <td className="px-3 py-1.5">
                {l.threshold.toFixed(1)}
                {l.threshold === c.threshold && <span className="ml-2 text-xs text-ink-3">đang dùng</span>}
                {l.threshold === c.suggested && <span className="ml-2 text-xs text-indigo-700">khớp nhất</span>}
              </td>
              <td className="px-3 py-1.5">{l.passed}</td>
              <td className="px-3 py-1.5">{l.matched}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
