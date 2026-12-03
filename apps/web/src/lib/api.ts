import { createApiClient } from "@lecture-assistant/api-client";

import { env } from "./env";

/** The one API client for the web app. All calls to our API go through it. */
export const api = createApiClient(env.apiBaseUrl);
