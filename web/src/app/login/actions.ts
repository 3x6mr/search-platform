"use server";

import { headers } from "next/headers";
import { redirect } from "next/navigation";
import { clearLoginFailures, loginBlockedFor, recordLoginFailure } from "@/lib/login-limit";
import { createClient } from "@/lib/supabase/server";
import { safeNextPath } from "@/lib/safe-redirect";

export type LoginState = { error: string | null; email: string };

export async function signIn(_prev: LoginState, formData: FormData): Promise<LoginState> {
  const email = String(formData.get("email") ?? "").trim();
  const password = String(formData.get("password") ?? "");
  const next = safeNextPath(String(formData.get("next") ?? "/"));

  if (!email || !password) {
    return { error: "Enter your email and password.", email };
  }

  const ip = ((await headers()).get("x-forwarded-for") ?? "").split(",")[0].trim() || "unknown";
  const keys = [`ip:${ip}`, `email:${email.toLowerCase()}`];
  const wait = loginBlockedFor(keys);
  if (wait) {
    return { error: `Too many attempts. Try again in ${Math.ceil(wait / 60)} min.`, email };
  }

  const supabase = await createClient();
  const { error } = await supabase.auth.signInWithPassword({ email, password });
  if (error) {
    recordLoginFailure(keys);
    // Same message for unknown email and wrong password, so accounts can't be probed.
    return { error: "Incorrect email or password.", email };
  }
  clearLoginFailures(keys);

  redirect(next);
}
