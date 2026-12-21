import { Suspense } from "react";
import { Loading } from "@/components/ui";
import { JobView } from "./job-view";

export default function JobPage({ params }: PageProps<"/jobs/[id]">) {
  return (
    <Suspense fallback={<Loading />}>
      <JobView params={params} />
    </Suspense>
  );
}
