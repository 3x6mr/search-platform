import Link from "next/link";
import { SignupForm } from "./signup-form";

export const metadata = { title: "Create account · Search Platform" };

export default function SignupPage() {
  return (
    <main className="flex flex-1 items-center justify-center px-4 py-16">
      <div className="w-full max-w-sm">
        <h1 className="text-2xl font-semibold tracking-tight">
          Create an account
        </h1>
        <p className="mt-1 mb-8 text-sm text-muted">
          Upload your files, then search inside them.
        </p>
        <SignupForm />
        <p className="mt-6 text-sm text-muted">
          Already have an account?{" "}
          <Link href="/login" className="font-medium text-foreground underline">
            Sign in
          </Link>
        </p>
      </div>
    </main>
  );
}
