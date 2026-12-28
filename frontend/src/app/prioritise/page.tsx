import type { Metadata } from "next";

import { PrioritiseView } from "@/components/prioritise-view";

export const metadata: Metadata = { title: "Prioritise" };

export default function PrioritisePage() {
  return <PrioritiseView />;
}
