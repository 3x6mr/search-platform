import { Suspense } from "react";
import { AppNav } from "@/components/app-nav";
import { requireUser } from "@/lib/auth";

// The header shell is static and renders instantly; anything that reads the
// session streams in behind a Suspense boundary.
export default function AppLayout({ children }: LayoutProps<"/">) {
  return (
    <div className="flex flex-1 flex-col">
      <header className="border-b border-border">
        <div className="mx-auto flex h-14 max-w-5xl items-center justify-between px-4">
          <div className="flex items-center gap-6">
            <span className="font-semibold tracking-tight">Search Platform</span>
            <Suspense fallback={<div className="h-8 w-36" />}>
              <AppNav />
            </Suspense>
          </div>
          <Suspense fallback={<div className="h-4 w-48 animate-pulse rounded bg-border" />}>
            <UserMenu />
          </Suspense>
        </div>
      </header>
      <main className="mx-auto w-full max-w-5xl flex-1 px-4 py-10">
        <Suspense fallback={<PageSkeleton />}>
          <RequireUser>{children}</RequireUser>
        </Suspense>
      </main>
    </div>
  );
}

async function UserMenu() {
  const user = await requireUser();
  return (
    <div className="flex items-center gap-4 text-sm">
      <span className="hidden text-muted sm:inline">{user.email}</span>
      <form action="/auth/signout" method="post">
        <button type="submit" className="font-medium hover:underline">
          Sign out
        </button>
      </form>
    </div>
  );
}

// Defense in depth: the proxy already redirects signed-out visitors, but
// private content never renders without a verified user.
async function RequireUser({ children }: { children: React.ReactNode }) {
  await requireUser();
  return <>{children}</>;
}

function PageSkeleton() {
  return (
    <div className="space-y-3">
      <div className="h-7 w-40 animate-pulse rounded bg-border" />
      <div className="h-4 w-72 animate-pulse rounded bg-border" />
    </div>
  );
}
