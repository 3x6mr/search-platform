import { apiFetch } from "@/lib/api";

type Me = { id: string; email: string | null };

async function loadMe(): Promise<{ me: Me | null; error: string | null }> {
  try {
    const res = await apiFetch("/me");
    if (!res.ok) return { me: null, error: `The API answered ${res.status}.` };
    return { me: (await res.json()) as Me, error: null };
  } catch {
    return { me: null, error: "The API can't be reached." };
  }
}

export default async function HomePage() {
  const { me, error } = await loadMe();

  return (
    <section>
      <h1 className="text-2xl font-semibold tracking-tight">Your files</h1>
      <p className="mt-1 text-sm text-muted">Uploads and search arrive in the next phases.</p>

      <div className="mt-8 rounded-lg border border-border p-4 text-sm">
        {me ? (
          <p>
            <span className="font-medium">API connected.</span>{" "}
            <span className="text-muted">Signed in as {me.email} ({me.id}).</span>
          </p>
        ) : (
          <p className="text-danger">{error}</p>
        )}
      </div>
    </section>
  );
}
