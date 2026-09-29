import createClient from "openapi-fetch";

import type { paths } from "./schema";

/** Typed API client. Paths and payloads come from the generated OpenAPI schema. */
export const api = createClient<paths>({
  baseUrl: new URL("/api", window.location.origin).href,
  // Resolve fetch per call (openapi-fetch otherwise captures it at creation), so tests can stub it.
  fetch: (request) => globalThis.fetch(request),
});
