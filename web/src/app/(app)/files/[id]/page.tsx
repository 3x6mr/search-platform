import { Suspense } from "react";
import { FileView } from "@/components/file-view";

export const metadata = { title: "File · Search Platform" };

export default function FilePage() {
  return (
    <Suspense fallback={<div className="h-[70vh] animate-pulse rounded-lg bg-border" />}>
      <FileView />
    </Suspense>
  );
}
