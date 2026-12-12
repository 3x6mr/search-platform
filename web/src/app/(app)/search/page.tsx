import { Suspense } from "react";
import { SearchView } from "@/components/search-view";

export const metadata = { title: "Search · Search Platform" };

export default function SearchPage() {
  return (
    <Suspense fallback={<div className="h-11 animate-pulse rounded-lg bg-border" />}>
      <SearchView />
    </Suspense>
  );
}
