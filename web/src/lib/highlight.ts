/** Words to highlight from a websearch-style query: drops quotes, `or` and `-excluded` words. */
export function queryTerms(q: string): string[] {
  return q
    .replace(/"/g, " ")
    .split(/\s+/)
    .filter((w) => w && !w.startsWith("-") && w.toLowerCase() !== "or")
    .map((w) => w.replace(/[^\p{L}\p{N}]/gu, ""))
    .filter((w) => w.length > 0);
}

const ACCENTS: Record<string, string> = {
  a: "aàáâãäåā", c: "cçćč", e: "eèéêëēė", i: "iìíîïī", n: "nñń", o: "oòóôõöøō", s: "sśš", u: "uùúûüū",
  y: "yýÿ", z: "zźżž",
};

function escapeRegex(s: string) {
  return s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

/** A regex matching any of the terms as whole words, ignoring case and accents. */
export function termsRegex(terms: string[]): RegExp | null {
  if (!terms.length) return null;
  const alts = terms.map((t) =>
    [...t.toLowerCase().normalize("NFD").replace(/\p{M}/gu, "")]
      .map((ch) => (ACCENTS[ch] ? `[${ACCENTS[ch]}]` : escapeRegex(ch)))
      .join(""),
  );
  return new RegExp(`(?<![\\p{L}\\p{N}])(?:${alts.join("|")})(?![\\p{L}\\p{N}])`, "giu");
}

function escapeHtml(s: string) {
  return s.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]!);
}

/** HTML for one PDF text item: every piece escaped, matches wrapped in <mark>. */
export function markTerms(text: string, re: RegExp | null): string {
  if (!re) return escapeHtml(text);
  let out = "";
  let last = 0;
  for (const m of text.matchAll(re)) {
    out += escapeHtml(text.slice(last, m.index)) + `<mark>${escapeHtml(m[0])}</mark>`;
    last = m.index! + m[0].length;
  }
  return out + escapeHtml(text.slice(last));
}
