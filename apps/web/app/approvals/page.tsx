import { Suspense } from "react";
import { Loading } from "@/components/ui";
import { ApprovalsView } from "./approvals-view";

export default function ApprovalsPage() {
  return (
    <Suspense fallback={<Loading />}>
      <ApprovalsView />
    </Suspense>
  );
}
