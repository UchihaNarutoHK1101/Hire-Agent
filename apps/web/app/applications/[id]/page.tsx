import { Suspense } from "react";
import { Loading } from "@/components/ui";
import { ApplicationView } from "./application-view";

export default function ApplicationPage({ params }: PageProps<"/applications/[id]">) {
  return (
    <Suspense fallback={<Loading />}>
      <ApplicationView params={params} />
    </Suspense>
  );
}
