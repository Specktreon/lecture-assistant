/** RFC 9457 problem bodies from our API: `type` is urn:lecture-assistant:problem:<code>. */

const PREFIX = "urn:lecture-assistant:problem:";

export function problemCode(error: unknown): string | null {
  if (typeof error !== "object" || error === null) return null;
  const type = (error as { type?: unknown }).type;
  if (typeof type === "string" && type.startsWith(PREFIX)) return type.slice(PREFIX.length);
  const status = (error as { status?: unknown }).status;
  return typeof status === "number" ? `http-${status}` : null;
}
