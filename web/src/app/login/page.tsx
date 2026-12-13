import Link from "next/link";
import { Suspense } from "react";
import { safeNextPath } from "@/lib/safe-redirect";
import { LoginForm } from "./login-form";

export const metadata = { title: "Sign in · Search Platform" };

export default function LoginPage({ searchParams }: PageProps<"/login">) {
  return (
    <main className="flex flex-1 items-center justify-center px-4 py-16">
      <div className="w-full max-w-sm">
        <h1 className="text-2xl font-semibold tracking-tight">Sign in</h1>
        <p className="mt-1 mb-8 text-sm text-muted">
          Search inside your documents and videos.
        </p>
        <Suspense fallback={<LoginForm next="/" />}>
          <LoginFormWithNext searchParams={searchParams} />
        </Suspense>
        <p className="mt-6 text-sm text-muted">
          New here?{" "}
          <Link
            href="/signup"
            className="font-medium text-foreground underline"
          >
            Create an account
          </Link>
        </p>
      </div>
    </main>
  );
}

async function LoginFormWithNext({
  searchParams,
}: {
  searchParams: PageProps<"/login">["searchParams"];
}) {
  const { next } = await searchParams;
  return (
    <LoginForm
      next={safeNextPath(typeof next === "string" ? next : undefined)}
    />
  );
}
