"use client";

import Link from "next/link";
import { use, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { ArrowLeftIcon } from "@/components/icons";
import { Card, ErrorText, Loading, Tabs } from "@/components/ui";
import { RubricEditor } from "./rubric-editor";
import { Pipeline } from "./pipeline";
import { ThresholdCard } from "./threshold-card";

export function JobView({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const job = useQuery({ queryKey: ["job", id], queryFn: () => api.job(id) });
  const [tab, setTab] = useState<"pipeline" | "rubric" | "jd">("pipeline");

  if (job.error) return <ErrorText error={job.error} />;
  if (!job.data) return <Loading />;
  const j = job.data;
  const total = Object.values(j.counts).reduce((a, b) => a + b, 0);

  return (
    <div className="flex flex-col gap-5">
      <div>
        <Link href="/jobs" className="mb-3 inline-flex items-center gap-1.5 text-[13px] font-medium text-ink-3 hover:text-ink">
          <ArrowLeftIcon width={14} height={14} /> Vị trí tuyển
        </Link>
        <h1 className="text-2xl font-semibold tracking-tight">{j.title}</h1>
        <p className="mt-1 text-sm text-ink-3">
          {total} hồ sơ · rubric {j.rubric.length ? `${j.rubric.length} tiêu chí` : "chưa có"}
        </p>
      </div>
      <Tabs
        tabs={[
          ["pipeline", "Ứng viên"],
          ["rubric", `Rubric chấm điểm (${j.rubric.length})`],
          ["jd", "Mô tả công việc"],
        ] as const}
        value={tab}
        onChange={setTab}
      />
      {tab === "pipeline" && <Pipeline job={j} openRubric={() => setTab("rubric")} />}
      {tab === "rubric" && (
        <>
          <RubricEditor job={j} />
          <ThresholdCard job={j} />
        </>
      )}
      {tab === "jd" && (
        <Card>
          <pre className="max-w-3xl font-sans text-sm leading-relaxed whitespace-pre-wrap text-ink-2">{j.jd_text}</pre>
        </Card>
      )}
    </div>
  );
}
