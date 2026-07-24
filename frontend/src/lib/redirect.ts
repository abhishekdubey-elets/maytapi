/** Post-login redirect handling. */

const DEFAULT_NEXT = '/dashboard';

/**
 * Reduce a caller-supplied `?next=` to a safe same-origin path.
 *
 * The value reaches us from a URL, so it is attacker-controllable: anyone can mail a victim a
 * `/login?next=https://evil.example` link and use the trusted domain as a redirect launchpad. Only
 * plain absolute paths are allowed through — never a full URL, never a protocol-relative `//host`
 * (which browsers resolve to another origin), and never a backslash variant that some parsers
 * normalise to `//`.
 */
export function safeNext(raw: string | null | undefined): string {
  if (!raw) return DEFAULT_NEXT;
  let value = raw.trim();
  try {
    value = decodeURIComponent(value);
  } catch {
    return DEFAULT_NEXT; // malformed percent-encoding
  }
  if (!value.startsWith('/')) return DEFAULT_NEXT; // absolute URL or scheme-relative
  if (value.startsWith('//') || value.startsWith('/\\')) return DEFAULT_NEXT;
  if (/[\x00-\x1f]/.test(value)) return DEFAULT_NEXT; // control characters
  return value;
}
