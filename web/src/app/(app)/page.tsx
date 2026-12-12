import { Suspense } from "react";
import { apiFetch } from "@/lib/api";

type Me = { id: string; email: string | null };

export default function HomePage() {
  return (
    <section>
      <h1 className="text-2xl font-semibold tracking-tight">Your files</h1>
      <p className="mt-1 text-sm text-muted">Uploads and search arrive in the next phases.</p>

      <div className="mt-8 rounded-lg border border-border p-4 text-sm">
        <Suspense fallback={<div className="h-4 w-80 animate-pulse rounded bg-border" />}>
          <ApiStatus />
        </Suspense>
      </div>
    </section>
  );
}

async function ApiStatus() {
  let me: Me | null = null;
  let error: string | null = null;
  try {
    const res = await apiFetch("/me");
    if (res.ok) me = (await res.json()) as Me;
    else error = `The API answered ${res.status}.`;
  } catch {
    error = "The API can't be reached.";
  }

  if (!me) return <p className="text-danger">{error}</p>;
  return (
    <p>
      <span className="font-medium">API connected.</span>{" "}
      <span className="text-muted">
        Signed in as {me.email} ({me.id}).
      </span>
    </p>
  );
}
