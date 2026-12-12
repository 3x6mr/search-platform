"use client";

import Link from "next/link";

/** Friendly failure screen: what happened, what to do, and a reference for support. */
export function ErrorState({ error, retry }: { error: unknown; retry: () => void }) {
  const digest = error instanceof Error && "digest" in error ? String(error.digest ?? "") : "";
  return (
    <div role="alert" className="mx-auto max-w-md py-16 text-center">
      <h1 className="text-lg font-semibold tracking-tight">Something went wrong</h1>
      <p className="mt-2 text-sm text-muted">
        This page couldn’t load. It’s usually temporary — try again, or go back to your files.
      </p>
      <div className="mt-6 flex justify-center gap-3 text-sm">
        <button onClick={retry} className="rounded-md bg-foreground px-3 py-1.5 font-medium text-background">
          Try again
        </button>
        <Link href="/" className="rounded-md border border-border px-3 py-1.5 hover:bg-border/50">
          Your files
        </Link>
      </div>
      {digest && <p className="mt-6 font-mono text-xs text-muted">Reference: {digest}</p>}
    </div>
  );
}
