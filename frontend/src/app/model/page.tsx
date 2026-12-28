import type { Metadata } from "next";

import { ModelView } from "@/components/model-view";

export const metadata: Metadata = { title: "Model & data" };

export default function ModelPage() {
  return <ModelView />;
}
