import type { Metadata } from "next";
import { ObjectiveView } from "./objective-view";

export const metadata: Metadata = { title: "Objective" };

export default async function ObjectivePage({ params }: { params: Promise<{ id: string }> }) {
  return <ObjectiveView id={(await params).id} />;
}
