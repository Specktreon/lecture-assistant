// NEXT_PUBLIC_* values are inlined at build time, so each must be read by its literal name.
const apiBaseUrl = process.env.NEXT_PUBLIC_API_BASE_URL;

if (!apiBaseUrl) {
  throw new Error("NEXT_PUBLIC_API_BASE_URL is not set. Copy .env.example to .env.");
}

export const env = {
  apiBaseUrl,
} as const;
