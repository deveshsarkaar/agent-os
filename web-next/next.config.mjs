/** @type {import('next').NextConfig} */
const backendOrigin = process.env.BACKEND_ORIGIN || "http://127.0.0.1:8000";

const nextConfig = {
  reactStrictMode: true,
  async rewrites() {
    // Same /api/* contract as the FastAPI app; dev and `next start` proxy to the backend.
    return [{ source: "/api/:path*", destination: backendOrigin + "/api/:path*" }];
  },
};

export default nextConfig;
