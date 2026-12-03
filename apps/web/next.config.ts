import { existsSync } from "node:fs";

import type { NextConfig } from "next";
import createNextIntlPlugin from "next-intl/plugin";

// One .env for the whole repo. Variables already set (CI, hosting) win over the file.
const rootEnvFile = new URL("../../.env", import.meta.url);
if (existsSync(rootEnvFile)) process.loadEnvFile(rootEnvFile);

const withNextIntl = createNextIntlPlugin("./src/i18n/request.ts");

const nextConfig: NextConfig = {
  reactStrictMode: true,
  poweredByHeader: false,
  transpilePackages: ["@lecture-assistant/api-client"],
};

export default withNextIntl(nextConfig);
