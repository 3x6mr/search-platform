import "server-only";
import { env } from "@/lib/env";
import { createClient } from "@/lib/supabase/server";

/** Calls the FastAPI backend with the signed-in user's access token. */
export async function apiFetch(path: string, init: RequestInit = {}): Promise<Response> {
  const supabase = await createClient();
  const { data } = await supabase.auth.getSession();
  const token = data.session?.access_token;
  if (!token) throw new Error("Not signed in");

  return fetch(`${env.apiUrl}${path}`, {
    ...init,
    headers: { ...init.headers, Authorization: `Bearer ${token}` },
    cache: "no-store",
  });
}
