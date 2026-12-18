export type Route =
  | { kind: "assessment"; token: string }
  | { kind: "offer"; token: string }
  | { kind: "app" };

const TOKEN_PATTERN = /^\/(assessment|offer)\/([A-Za-z0-9_-]{16,256})\/?$/;

/** Map the browser path to the candidate pages or the HR application. */
export function resolveRoute(pathname: string): Route {
  const match = pathname.match(TOKEN_PATTERN);
  if (!match) return { kind: "app" };
  return match[1] === "assessment"
    ? { kind: "assessment", token: match[2] }
    : { kind: "offer", token: match[2] };
}
