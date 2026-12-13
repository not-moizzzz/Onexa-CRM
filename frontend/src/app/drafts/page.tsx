import { Suspense } from "react";
import DraftsView from "@/views/DraftsView";

export default function Page() {
  return (
    <Suspense fallback={null}>
      <DraftsView />
    </Suspense>
  );
}
