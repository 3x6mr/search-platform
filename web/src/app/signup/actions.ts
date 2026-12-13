"use server";

import { headers } from "next/headers";
import { redirect } from "next/navigation";
import { recordSignup, signupBlockedFor } from "@/lib/signup-limit";
import { createClient } from "@/lib/supabase/server";

export type SignupState = {
  error: string | null;
  notice: string | null;
  email: string;
};

const MIN_PASSWORD = 8;
const MAX_PASSWORD = 72; // bcrypt ignores anything longer

export async function signUp(
  _prev: SignupState,
  formData: FormData,
): Promise<SignupState> {
  const email = String(formData.get("email") ?? "").trim();
  const password = String(formData.get("password") ?? "");
  const confirm = String(formData.get("confirm") ?? "");
  const fail = (error: string): SignupState => ({ error, notice: null, email });

  if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email))
    return fail("Enter a valid email address.");
  if (password.length < MIN_PASSWORD)
    return fail(`Use a password of at least ${MIN_PASSWORD} characters.`);
  if (password.length > MAX_PASSWORD)
    return fail(`Use a password of at most ${MAX_PASSWORD} characters.`);
  if (password !== confirm) return fail("The two passwords don't match.");

  const ip =
    ((await headers()).get("x-forwarded-for") ?? "").split(",")[0].trim() ||
    "unknown";
  const wait = signupBlockedFor(ip);
  if (wait)
    return fail(
      `Too many new accounts from this network. Try again in ${Math.ceil(wait / 60)} min.`,
    );
  recordSignup(ip);

  const supabase = await createClient();
  const { data, error } = await supabase.auth.signUp({ email, password });
  if (error) {
    if (error.code === "weak_password") {
      return fail(
        "That password is too common or has appeared in a data breach. Choose another.",
      );
    }
    if (error.code === "over_email_send_rate_limit" || error.status === 429) {
      return fail("Too many sign-ups right now. Try again in a few minutes.");
    }
    return fail(
      "Couldn't create the account. If you already have one, sign in.",
    );
  }
  if (!data.session) {
    // The project still requires email confirmation.
    return {
      error: null,
      notice:
        "Account created. Confirm it from the email we sent, then sign in.",
      email,
    };
  }

  redirect("/");
}
