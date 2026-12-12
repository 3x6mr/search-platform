import Link from "next/link";

export default function NotFound() {
  return (
    <main className="mx-auto max-w-md px-4 py-24 text-center">
      <p className="font-mono text-xs text-muted">404</p>
      <h1 className="mt-2 text-lg font-semibold tracking-tight">This page doesn’t exist</h1>
      <p className="mt-2 text-sm text-muted">The link may be old, or the file may have been deleted.</p>
      <div className="mt-6 flex justify-center gap-3 text-sm">
        <Link href="/" className="rounded-md bg-foreground px-3 py-1.5 font-medium text-background">
          Your files
        </Link>
        <Link href="/search" className="rounded-md border border-border px-3 py-1.5 hover:bg-border/50">
          Search
        </Link>
      </div>
    </main>
  );
}
