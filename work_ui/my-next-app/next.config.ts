import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  async rewrites() {
    const api = (process.env.FASTAPI_URL ?? "http://127.0.0.1:8000").replace(/\/$/, "");
    return [
      { source: "/api/cameras", destination: `${api}/api/cameras` },
      { source: "/api/cameras/:path*", destination: `${api}/api/cameras/:path*` },
    ];
  },
  /* Next.js 설정 */
  experimental: {
    agentFeedback: true,
  },
  cacheComponents: true,
  partialPrefetching: true,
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
