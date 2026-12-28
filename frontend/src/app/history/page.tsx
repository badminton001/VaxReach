import type { Metadata } from "next";
import { Suspense } from "react";

import { HistoryView } from "@/components/history/history-view";
import { Spinner } from "@/components/ui";

export const metadata: Metadata = { title: "History" };

export default function HistoryPage() {
  return (
    <Suspense fallback={<div className="p-6"><Spinner /></div>}>
      <HistoryView />
    </Suspense>
  );
}
