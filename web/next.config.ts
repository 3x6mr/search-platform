import type { NextConfig } from "next";

const isDev = process.env.NODE_ENV === "development";
const supabase = process.env.NEXT_PUBLIC_SUPABASE_URL ?? "";
const api = process.env.NEXT_PUBLIC_API_URL ?? "";
// Presigned upload/download URLs point at the R2 S3 endpoint of the account.
const r2 = "https://*.r2.cloudflarestorage.com";

// Scripts: our own origin only, no third-party code. Next.js streams page data in inline
// <script> tags, so with pre-rendered (PPR) pages a hash/SRI-only policy blocks hydration
// and nonces would force every page to render per request; 'unsafe-inline' is the
// documented choice for that case. XSS is prevented at the source instead: document
// content and file names are only ever rendered as text, never as HTML.
// 'wasm-unsafe-eval' lets pdf.js run its WebAssembly image decoders.
const csp = [
  "default-src 'self'",
  `script-src 'self' 'unsafe-inline' 'wasm-unsafe-eval'${isDev ? " 'unsafe-eval'" : ""}`,
  "style-src 'self' 'unsafe-inline'", // style attributes (PDF text layer positions)
  "img-src 'self' blob: data:",
  "font-src 'self' data:",
  `connect-src 'self' ${supabase} ${api} ${r2}`,
  `media-src 'self' blob: ${r2}`,
  "worker-src 'self' blob:",
  "object-src 'none'",
  "base-uri 'self'",
  "form-action 'self'",
  "frame-ancestors 'none'",
  ...(api.startsWith("https://") ? ["upgrade-insecure-requests"] : []),
].join("; ");

const securityHeaders = [
  { key: "Content-Security-Policy", value: csp },
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "Referrer-Policy", value: "no-referrer" },
  { key: "X-Frame-Options", value: "DENY" },
  { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=(), payment=()" },
  ...(isDev ? [] : [{ key: "Strict-Transport-Security", value: "max-age=63072000; includeSubDomains" }]),
];

const nextConfig: NextConfig = {
  cacheComponents: true,
  partialPrefetching: true,
  poweredByHeader: false,
  async headers() {
    return [{ source: "/(.*)", headers: securityHeaders }];
  },
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
