"use client";

import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api, type Criterion, type Job } from "@/lib/api";
import { useReviewer } from "@/lib/reviewer";
import { InfoIcon, PlusIcon, SparkIcon, XIcon } from "@/components/icons";
import { Button, Card, ErrorText, inputClass } from "@/components/ui";

// Categorical slots in fixed order (validated palette): one colour per criterion, by position.
const SLOTS = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"];

type Row = Omit<Criterion, "weight"> & { points: number };

/** The API stores weights as fractions that sum to 1; people edit them as points (1–10). */
function toRows(rubric: Criterion[]): Row[] {
  const max = Math.max(...rubric.map((c) => c.weight), 0) || 1;
  return rubric.map(({ weight, ...c }) => ({ ...c, points: Math.max(1, Math.round((weight / max) * 5)) }));
}

const EMPTY: Row = { name: "", description: "", points: 3, must_have: false };

export function RubricEditor({ job }: { job: Job }) {
  const qc = useQueryClient();
  const reviewer = useReviewer();
  const [rows, setRows] = useState<Row[]>(() => toRows(job.rubric));
  const onSaved = (j: Job) => {
    qc.setQueryData(["job", job.id], j);
    qc.invalidateQueries({ queryKey: ["jobs"] });
    qc.invalidateQueries({ queryKey: ["threshold", job.id] });
    setRows(toRows(j.rubric));
  };
  const save = useMutation({
    mutationFn: () =>
      api.saveRubric(
        job.id,
        rows.map(({ points, ...c }) => ({ ...c, weight: points })),
        reviewer || "user",
      ),
    onSuccess: onSaved,
  });
  const generate = useMutation({ mutationFn: () => api.generateRubric(job.id), onSuccess: onSaved });
  const update = (i: number, patch: Partial<Row>) => setRows((r) => r.map((c, k) => (k === i ? { ...c, ...patch } : c)));
  const sum = rows.reduce((a, c) => a + (Number(c.points) || 0), 0) || 1;
  const share = (c: Row) => Math.round(((Number(c.points) || 0) / sum) * 100);
  const countOk = rows.length >= 4 && rows.length <= 8;

  return (
    <div className="grid items-start gap-6 xl:grid-cols-[minmax(0,7fr)_minmax(0,3fr)]">
      <Card
        title="Rubric chấm điểm"
        subtitle="4 đến 8 tiêu chí. Mỗi CV được chấm 0–5 trên từng tiêu chí, kèm trích dẫn từ CV."
        actions={
          <div className="flex gap-2">
            <Button variant="secondary" size="sm" onClick={() => generate.mutate()} disabled={generate.isPending}>
              <SparkIcon width={14} height={14} />
              {generate.isPending ? "LLM đang sinh, có thể vài phút…" : "Sinh từ JD bằng LLM"}
            </Button>
            <Button size="sm" onClick={() => save.mutate()} disabled={save.isPending || !countOk}>
              Lưu rubric
            </Button>
          </div>
        }
      >
        <div className="mb-5">
          <div className="mb-1.5 flex items-center justify-between text-xs text-ink-3">
            <span>Tỷ trọng trong điểm tổng</span>
            <span>100%</span>
          </div>
          <div className="flex h-3 gap-[2px] overflow-hidden rounded-full">
            {rows.map((c, i) => (
              <span
                key={i}
                title={`${c.name || "Tiêu chí " + (i + 1)}: ${share(c)}%`}
                className="h-full first:rounded-l-full last:rounded-r-full"
                style={{ width: `${share(c)}%`, background: SLOTS[i % SLOTS.length] }}
              />
            ))}
          </div>
        </div>

        <ol className="flex flex-col gap-3">
          {rows.map((c, i) => (
            <li key={i} className="grid gap-x-5 gap-y-2 rounded-lg border border-line p-3 md:grid-cols-[minmax(0,1fr)_14rem]">
              <div className="flex min-w-0 flex-col gap-2">
                <div className="flex items-center gap-2">
                  <span className="size-2.5 shrink-0 rounded-full" style={{ background: SLOTS[i % SLOTS.length] }} />
                  <input
                    value={c.name}
                    onChange={(e) => update(i, { name: e.target.value })}
                    placeholder="Tên tiêu chí"
                    className={`${inputClass} font-medium`}
                  />
                </div>
                <textarea
                  value={c.description}
                  rows={2}
                  onChange={(e) => update(i, { description: e.target.value })}
                  placeholder="Mô tả cụ thể để model biết chấm gì (model đọc phần này)"
                  className={`${inputClass} resize-y text-[13px] text-ink-2`}
                />
              </div>
              <div className="flex flex-col justify-between gap-2">
                <div>
                  <div className="flex items-baseline justify-between text-xs">
                    <span className="font-medium text-ink-3">Mức quan trọng</span>
                    <span className="tabular-nums">
                      <b className="text-sm font-semibold text-ink">{c.points}</b>
                      <span className="text-ink-3">/10 · chiếm {share(c)}%</span>
                    </span>
                  </div>
                  <input
                    type="range"
                    min={1}
                    max={10}
                    value={c.points}
                    onChange={(e) => update(i, { points: Number(e.target.value) })}
                    className="mt-1.5 w-full accent-indigo-600"
                    aria-label={`Mức quan trọng của ${c.name}`}
                  />
                </div>
                <div className="flex items-center justify-between">
                  <label className="flex items-center gap-2 text-[13px] text-ink-2">
                    <input
                      type="checkbox"
                      checked={c.must_have}
                      onChange={(e) => update(i, { must_have: e.target.checked })}
                      className="size-4 accent-indigo-600"
                    />
                    Bắt buộc
                  </label>
                  <button
                    onClick={() => setRows((r) => r.filter((_, k) => k !== i))}
                    className="flex items-center gap-1 rounded-lg px-2 py-1 text-xs text-ink-3 hover:bg-rose-50 hover:text-rose-600"
                  >
                    <XIcon width={14} height={14} /> Xoá
                  </button>
                </div>
              </div>
            </li>
          ))}
        </ol>
        <div className="mt-4 flex flex-wrap items-center gap-3">
          <Button variant="secondary" size="sm" onClick={() => setRows((r) => [...r, { ...EMPTY }])} disabled={rows.length >= 8}>
            <PlusIcon width={14} height={14} /> Thêm tiêu chí
          </Button>
          {!countOk && <span className="text-sm text-amber-700">Cần từ 4 đến 8 tiêu chí để lưu.</span>}
          <ErrorText error={save.error ?? generate.error} />
          {save.isSuccess && <span className="text-sm text-emerald-700">Đã lưu. CV chấm sau sẽ dùng rubric này.</span>}
        </div>
      </Card>

      <WeightsHelp rows={rows} share={share} cut={job.shortlist_threshold.toFixed(1)} />
    </div>
  );
}

function WeightsHelp({ rows, share, cut }: { rows: Row[]; share: (c: Row) => number; cut: string }) {
  const top = [...rows].sort((a, b) => b.points - a.points)[0];
  return (
    <Card title={<span className="flex items-center gap-2"><InfoIcon className="text-indigo-600" /> Trọng số hoạt động thế nào</span>}>
      <div className="flex flex-col gap-4 text-[13px] leading-relaxed text-ink-2">
        <p>
          <b className="text-ink">Mức quan trọng</b> (1–10) chỉ so các tiêu chí với nhau. Hệ thống
          quy đổi thành <b className="text-ink">tỷ trọng %</b> sao cho tổng luôn là 100%. Tiêu chí
          mức 6 nặng gấp đôi tiêu chí mức 3.
        </p>
        <div className="rounded-lg bg-slate-50 p-3 ring-1 ring-line">
          <p className="font-medium text-ink">Điểm tổng của một CV</p>
          <p className="mt-1">
            Mỗi tiêu chí được chấm 0–5. Điểm tổng = cộng (điểm × tỷ trọng), nên cũng nằm trên
            thang 0–5.
          </p>
          {top && top.name && (
            <p className="mt-2 text-ink-3">
              Ví dụ: CV được 4/5 ở “{top.name}” ({share(top)}%) thì tiêu chí này góp{" "}
              {((4 * share(top)) / 100).toFixed(2)} điểm vào tổng.
            </p>
          )}
        </div>
        <p>
          <b className="text-ink">Bắt buộc</b>: tiêu chí không thể thiếu. CV dưới 2 điểm ở tiêu chí
          này không được đề xuất mời, dù tổng điểm cao.
        </p>
        <ul className="flex flex-col gap-2">
          <li className="flex gap-2">
            <span className="mt-1.5 size-2 shrink-0 rounded-full bg-good" />
            <span><b className="text-ink">Từ {cut} trở lên</b> và mọi tiêu chí bắt buộc từ 2 trở lên: đề xuất mời phỏng vấn.</span>
          </li>
          <li className="flex gap-2">
            <span className="mt-1.5 size-2 shrink-0 rounded-full bg-critical" />
            <span><b className="text-ink">Dưới 2</b>, hoặc có tiêu chí bắt buộc dưới 2 mà tổng chưa tới {cut}: đề xuất từ chối.</span>
          </li>
          <li className="flex gap-2">
            <span className="mt-1.5 size-2 shrink-0 rounded-full bg-warning" />
            <span><b className="text-ink">Còn lại</b> (vùng phân vân): bạn quyết định ở hàng chờ duyệt.</span>
          </li>
        </ul>
        <p className="text-ink-3">
          Đề xuất nào cũng chỉ là bản nháp: không email nào được gửi khi bạn chưa duyệt.
        </p>
      </div>
    </Card>
  );
}
