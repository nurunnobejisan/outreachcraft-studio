import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  async rewrites() {
    return [
      {
        source: "/api/:path*",
        destination: "http://127.0.0.1:8000/api/:path*",
      },
      {
        source: "/b/:path*",
        destination: "http://127.0.0.1:8000/b/:path*",
      },
    ];
  },
};

export default nextConfig;
