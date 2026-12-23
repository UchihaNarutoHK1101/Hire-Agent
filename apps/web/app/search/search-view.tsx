"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, STAGE_LABEL, type SearchHit } from "@/lib/api";
import { SearchIcon } from "@/components/icons";
import { Badge, Button, Card, ErrorText, Initials, inputClass, Loading, PageHeader } from "@/components/ui";

const EXAMPLES = ["ai từng làm RAG?", "thu thập dữ liệu từ web", "React và TypeScript"];

export function SearchView() {
  const params = useSearchParams();
  const router = useRouter();
  // The question lives in the URL, so a search can be shared and Back works.
  const q = params.get("q") ?? "";
  const jobId = params.get("job") ?? "";
  const jobs = useQuery({ queryKey: ["jobs"], queryFn: api.jobs });
  const results = useQuery({
    queryKey: ["search", q, jobId],
    queryFn: () => api.search(q, jobId || undefined),
    enabled: q.length > 0,
  });

  const go = (nextQ: string, nextJob: string) => {
    const next = new URLSearchParams();
    if (nextQ) next.set("q", nextQ);
    if (nextJob) next.set("job", nextJob);
    router.push(`/search?${next}`);
  };
  const r = results.data;

  return (
    <>
      <PageHeader title="Tìm ứng viên" eyebrow="Kho hồ sơ">
        <span className="text-sm text-ink-3">
          Hỏi theo kinh nghiệm hoặc kỹ năng. Kết quả luôn kèm đoạn trích từ CV đã ẩn danh.
        </span>
      </PageHeader>

      <Card>
        <SearchForm key={q} q={q} onSearch={(text) => go(text, jobId)}>
          <select
            aria-label="Vị trí tuyển"
            value={jobId}
            onChange={(e) => go(q, e.target.value)}
            className={`${inputClass} sm:w-56`}
          >
            <option value="">Mọi vị trí</option>
            {jobs.data?.map((j) => (
              <option key={j.id} value={j.id}>
                {j.title}
              </option>
            ))}
          </select>
        </SearchForm>
        {!q && (
          <div className="mt-3 flex flex-wrap items-center gap-2 text-[13px] text-ink-3">
            Thử:
            {EXAMPLES.map((x) => (
              <button
                key={x}
                onClick={() => go(x, jobId)}
                className="rounded-md bg-slate-100 px-2 py-1 text-ink-2 hover:bg-slate-200"
              >
                {x}
              </button>
            ))}
          </div>
        )}
      </Card>

      <div className="mt-6 flex flex-col gap-3">
        <ErrorText error={results.error} />
        {results.isFetching && !r && <Loading label="Đang tìm…" />}
        {r?.problem && (
          <p className="rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-900 ring-1 ring-amber-200 ring-inset">
            Chưa dùng được model embedding nên chỉ tìm theo từ khoá. {r.problem}
          </p>
        )}
        {r && r.hits.length === 0 && (
          <Card>
            <p className="text-sm text-ink-2">
              {r.indexed === 0
                ? "Chưa có CV nào trong kho tìm kiếm. CV được thêm vào sau khi chấm."
                : `Không ứng viên nào trong ${r.indexed} CV phù hợp với câu hỏi này.`}
            </p>
          </Card>
        )}
        {r?.hits.map((h) => <Hit key={h.candidate_id} hit={h} />)}
        {r && r.hits.length > 0 && (
          <p className="text-xs text-ink-3">
            {r.hits.length} kết quả gần nhất trong {r.indexed} CV, xếp theo độ gần với câu hỏi. Đây không phải điểm
            đánh giá ứng viên.
          </p>
        )}
      </div>
    </>
  );
}

function SearchForm({
  q,
  onSearch,
  children,
}: {
  q: string;
  onSearch: (q: string) => void;
  children: React.ReactNode;
}) {
  const [text, setText] = useState(q);
  return (
    <form
      className="flex flex-col gap-3 sm:flex-row"
      onSubmit={(e) => {
        e.preventDefault();
        if (text.trim()) onSearch(text.trim());
      }}
    >
      <input
        type="search"
        aria-label="Câu hỏi"
        value={text}
        maxLength={300}
        onChange={(e) => setText(e.target.value)}
        placeholder="Ví dụ: ai từng làm RAG?"
        className={`${inputClass} flex-1`}
      />
      {children}
      <Button type="submit" disabled={!text.trim()}>
        <SearchIcon width={16} height={16} /> Tìm
      </Button>
    </form>
  );
}

function Hit({ hit }: { hit: SearchHit }) {
  return (
    <Card padded={false}>
      <div className="flex flex-wrap items-center gap-3 px-5 pt-4">
        <Initials name={hit.name} />
        <span className="font-semibold">{hit.name ?? "Chưa rõ tên"}</span>
        <div className="ml-auto flex flex-wrap gap-2">
          {hit.applications.map((a) => (
            <Link
              key={a.id}
              href={`/applications/${a.id}`}
              className="inline-flex items-center gap-2 text-[13px] font-medium text-indigo-700 hover:underline"
            >
              {a.job_title}
              <Badge>{STAGE_LABEL[a.stage] ?? a.stage}</Badge>
            </Link>
          ))}
        </div>
      </div>
      <ul className="flex flex-col gap-2 px-5 pt-3 pb-4">
        {hit.passages.map((p, i) => (
          <li key={i} className="border-l-2 border-amber-300 pl-3 text-[13px] leading-relaxed whitespace-pre-line text-ink-2">
            {p.text}
          </li>
        ))}
      </ul>
    </Card>
  );
}
