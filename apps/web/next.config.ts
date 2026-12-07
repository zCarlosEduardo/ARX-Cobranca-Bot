import type { NextConfig } from "next";
import { resolve } from "node:path";

// O .env fica na raiz do monorepo. Carrega-o para o servidor do Next (CONFIG_API_TOKEN do proxy /api/config/*).
// Variáveis já definidas no ambiente têm prioridade.
try {
  process.loadEnvFile(resolve(process.cwd(), "../../.env"));
} catch {
  /* sem .env na raiz: usa só o ambiente */
}

const nextConfig: NextConfig = {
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
