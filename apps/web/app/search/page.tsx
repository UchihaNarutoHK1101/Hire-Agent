import { Suspense } from "react";
import { Loading } from "@/components/ui";
import { SearchView } from "./search-view";

export default function Page() {
  return (
    <Suspense fallback={<Loading />}>
      <SearchView />
    </Suspense>
  );
}
