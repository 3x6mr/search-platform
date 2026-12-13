"use client";

import { useActionState } from "react";
import { signUp, type SignupState } from "./actions";

const initialState: SignupState = { error: null, notice: null, email: "" };
const field =
  "h-10 rounded-md border border-border bg-background px-3 text-sm outline-none focus-visible:ring-2 focus-visible:ring-accent";

export function SignupForm() {
  const [state, action, pending] = useActionState(signUp, initialState);

  return (
    <form action={action} className="flex flex-col gap-4" noValidate>
      <label className="flex flex-col gap-1.5 text-sm font-medium">
        Email
        <input
          name="email"
          type="email"
          autoComplete="email"
          required
          defaultValue={state.email}
          className={field}
        />
      </label>

      <div className="flex flex-col gap-1.5">
        <label className="flex flex-col gap-1.5 text-sm font-medium">
          Password
          <input
            name="password"
            type="password"
            autoComplete="new-password"
            required
            minLength={8}
            maxLength={72}
            aria-describedby="password-hint"
            className={field}
          />
        </label>
        {/* Outside the label, so the field's name is just "Password"; linked as its description. */}
        <span id="password-hint" className="text-xs text-muted">
          At least 8 characters.
        </span>
      </div>

      <label className="flex flex-col gap-1.5 text-sm font-medium">
        Confirm password
        <input
          name="confirm"
          type="password"
          autoComplete="new-password"
          required
          className={field}
        />
      </label>

      {state.error && (
        <p role="alert" className="text-sm text-danger">
          {state.error}
        </p>
      )}
      {state.notice && (
        <p role="status" className="text-sm">
          {state.notice}
        </p>
      )}

      <button
        type="submit"
        disabled={pending}
        className="mt-2 h-10 rounded-md bg-foreground text-sm font-medium text-background transition-opacity hover:opacity-90 disabled:opacity-50"
      >
        {pending ? "Creating account…" : "Create account"}
      </button>
    </form>
  );
}
