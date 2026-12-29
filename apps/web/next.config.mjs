/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  poweredByHeader: false,
  output: process.env.NEXT_OUTPUT === "standalone" ? "standalone" : undefined,
};

export default {
  ...nextConfig,
  async rewrites() {
    const apiBase = (process.env.API_BASE_URL ?? "http://127.0.0.1:8000").replace(/\/$/, "");
    return [{ source: "/media/:id", destination: `${apiBase}/api/v1/media/:id` }];
  },
};
