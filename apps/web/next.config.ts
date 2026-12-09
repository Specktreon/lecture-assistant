import { existsSync } from "node:fs";

import type { NextConfig } from "next";
import createNextIntlPlugin from "next-intl/plugin";

import { securityHeaders } from "./src/lib/security-headers";

// One .env for the whole repo. Variables already set (CI, hosting) win over the file.
const rootEnvFile = new URL("../../.env", import.meta.url);
if (existsSync(rootEnvFile)) process.loadEnvFile(rootEnvFile);

const withNextIntl = createNextIntlPlugin("./src/i18n/request.ts");

const nextConfig: NextConfig = {
  reactStrictMode: true,
  poweredByHeader: false,
  transpilePackages: ["@lecture-assistant/api-client"],
  async headers() {
    const headers = securityHeaders({ dev: process.env.NODE_ENV !== "production" });
    return [{ source: "/:path*", headers }];
  },
};

export default withNextIntl(nextConfig);
