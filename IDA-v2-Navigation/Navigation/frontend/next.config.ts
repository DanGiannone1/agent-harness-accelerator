import type { NextConfig } from "next";

// Proxies /api/* to the FastAPI backend so the browser only ever talks to
// localhost:3000 (same-origin) — no cross-origin fetch, so no CORS and no
// corporate-security/extension interference with a cross-origin call.
const BACKEND_URL = process.env.LAB7_BACKEND_URL || "http://localhost:8000";

const nextConfig: NextConfig = {
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${BACKEND_URL}/:path*` }];
  },
};

export default nextConfig;
