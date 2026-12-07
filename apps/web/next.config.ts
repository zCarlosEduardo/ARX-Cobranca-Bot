import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  cacheComponents: true,
  // A tela /configuracao chama /api/config/*; em dev isso vai para a config-api (apps/config-api).
  async rewrites() {
    const target = process.env.CONFIG_API_URL ?? "http://127.0.0.1:3101";
    return [{ source: "/api/config/:path*", destination: `${target}/api/config/:path*` }];
  },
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
