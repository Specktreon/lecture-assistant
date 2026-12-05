/**
 * Where to go after signing in. Only same-site paths are accepted, so a crafted
 * `?next=` link cannot send someone to another site (open redirect).
 */
export function safeReturnPath(value: string | null | undefined): string {
  if (!value || !value.startsWith("/") || value.startsWith("//") || value.startsWith("/\\")) {
    return "/";
  }
  return value;
}

/** The login page, remembering the page the visitor wanted. */
export function loginPath(current: string): string {
  const path = safeReturnPath(current);
  return path === "/" ? "/login" : `/login?next=${encodeURIComponent(path)}`;
}
