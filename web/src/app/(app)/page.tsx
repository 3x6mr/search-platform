import { FileManager } from "@/components/file-manager";

export default function HomePage() {
  return (
    <section>
      <h1 className="text-2xl font-semibold tracking-tight">Your files</h1>
      <p className="mt-1 mb-8 text-sm text-muted">
        Upload documents and videos. Once processed, they become searchable.
      </p>
      <FileManager />
    </section>
  );
}
