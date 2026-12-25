const AUTH_PATHS = ['/login', '/signup'];

/** Accept only same-app absolute paths, never protocol-relative or external URLs. */
export function safeNextPath(value: string | null | undefined): string | null {
  if (!value || !value.startsWith('/') || value.startsWith('//') || value.includes('\\')) {
    return null;
  }
  if (AUTH_PATHS.some((path) => value === path || value.startsWith(`${path}?`))) {
    return null;
  }
  return value;
}
