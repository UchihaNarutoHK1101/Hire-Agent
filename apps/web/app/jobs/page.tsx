"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { BriefcaseIcon } from "@/components/icons";
import { Badge, Button, Card, ErrorText, inputClass, Loading, PageHeader } from "@/components/ui";

export default function JobsPage() {
  const jobs = useQuery({ queryKey: ["jobs"], queryFn: api.jobs });
  const qc = useQueryClient();
  const router = useRouter();
  const [title, setTitle] = useState("");
  const [jd, setJd] = useState("");
  const create = useMutation({
    mutationFn: () => api.createJob(title.trim(), jd.trim()),
    onSuccess: (job) => {
      qc.invalidateQueries({ queryKey: ["jobs"] });
      router.push(`/jobs/${job.id}`);
    },
  });

  return (
    <>
      <PageHeader title="Vị trí tuyển" eyebrow="Tổng quan">
        <span className="text-sm text-ink-3">
          Mỗi vị trí có một rubric. CV được chấm theo rubric, mọi email đều chờ bạn duyệt.
        </span>
      </PageHeader>
      <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
        <div className="flex flex-col gap-3">
          <ErrorText error={jobs.error} />
          {jobs.isPending && <Loading />}
          {jobs.data?.length === 0 && (
            <Card>
              <p className="text-sm text-ink-3">Chưa có vị trí nào. Tạo vị trí đầu tiên ở bên phải.</p>
            </Card>
          )}
          {jobs.data?.map((j) => {
            const total = Object.values(j.counts).reduce((a, b) => a + b, 0);
            const waiting = j.counts.new ?? 0;
            const good = (j.counts.shortlisted ?? 0) + (j.counts.scheduled ?? 0) + (j.counts.hired ?? 0);
            return (
              <Link
                key={j.id}
                href={`/jobs/${j.id}`}
                className="group flex items-center gap-4 rounded-xl border border-line bg-white p-4 shadow-card transition hover:border-indigo-200 hover:shadow-md"
              >
                <span className="flex size-10 shrink-0 items-center justify-center rounded-lg bg-indigo-50 text-indigo-600">
                  <BriefcaseIcon />
                </span>
                <div className="min-w-0 flex-1">
                  <div className="font-semibold group-hover:text-indigo-700">{j.title}</div>
                  <div className="mt-1 flex min-w-0 items-center gap-2">
                    <Badge tone={j.rubric.length ? "green" : "amber"}>
                      {j.rubric.length ? `rubric ${j.rubric.length} tiêu chí` : "chưa có rubric"}
                    </Badge>
                    <span className="truncate text-[13px] text-ink-3">{summary(j.jd_text)}</span>
                  </div>
                </div>
                <dl className="grid shrink-0 grid-cols-3 gap-6 text-right">
                  <Stat label="Hồ sơ" value={total} />
                  <Stat label="Chưa chấm" value={waiting} />
                  <Stat label="Đạt" value={good} />
                </dl>
              </Link>
            );
          })}
        </div>

        <Card title="Tạo vị trí mới" subtitle="Dán JD, sau đó tạo rubric ở tab Rubric.">
          <form
            className="flex flex-col gap-3"
            onSubmit={(e) => {
              e.preventDefault();
              create.mutate();
            }}
          >
            <input
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="Tên vị trí, ví dụ AI Engineer Intern"
              className={inputClass}
            />
            <textarea
              value={jd}
              onChange={(e) => setJd(e.target.value)}
              placeholder="Dán mô tả công việc (JD)"
              rows={10}
              className={inputClass}
            />
            <ErrorText error={create.error} />
            <Button type="submit" disabled={!title.trim() || !jd.trim() || create.isPending}>
              {create.isPending ? "Đang tạo…" : "Tạo vị trí"}
            </Button>
          </form>
        </Card>
      </div>
    </>
  );
}

/** First real line of the JD (seeded JDs start with a front-matter block between ---). */
function summary(jd: string): string {
  const body = jd.startsWith("---") ? jd.slice(jd.indexOf("---", 3) + 3) : jd;
  const line = body.split("\n").map((l) => l.replace(/^#+\s*/, "").trim()).find((l) => l.length > 3);
  return line ?? "";
}

function Stat({ label, value }: { label: string; value: number }) {
  return (
    <div>
      <dt className="text-xs text-ink-3">{label}</dt>
      <dd className="text-lg font-semibold tabular-nums">{value}</dd>
    </div>
  );
}
