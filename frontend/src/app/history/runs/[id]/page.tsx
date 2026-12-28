import type { Metadata } from "next";
import { Suspense } from "react";

import { RunReplay } from "@/components/history/run-replay";
import { Spinner } from "@/components/ui";

export const metadata: Metadata = { title: "Run replay" };

export default function RunPage() {
  return (
    <Suspense fallback={<div className="p-6"><Spinner /></div>}>
      <RunReplay />
    </Suspense>
  );
}
