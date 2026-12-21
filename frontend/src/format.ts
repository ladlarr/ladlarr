export function minutes(value: number | null | undefined): string {
  if (value === null || value === undefined) return "";
  if (value < 60) return `${value} min`;
  const h = Math.floor(value / 60);
  const m = value % 60;
  return m ? `${h} hr ${m} min` : `${h} hr`;
}

export function ago(iso: string | null | undefined): string {
  if (!iso) return "never";
  const seconds = (Date.now() - new Date(iso).getTime()) / 1000;
  if (seconds < 60) return "just now";
  if (seconds < 3600) return `${Math.floor(seconds / 60)} min ago`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)} hr ago`;
  return `${Math.floor(seconds / 86400)} d ago`;
}

export function dateTime(iso: string): string {
  return new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

/** How a field stands for one recipe: its value, "not listed" on this recipe,
 * or "the site never publishes this". */
export type FieldState = { kind: "value"; text: string } | { kind: "missing" } | { kind: "unsupported" };

export function fieldState(
  supported: { supported: string[]; partial: string[] },
  key: string,
  text: string | null | undefined,
): FieldState {
  if (text) return { kind: "value", text };
  if (supported.supported.includes(key) || supported.partial.includes(key)) return { kind: "missing" };
  return { kind: "unsupported" };
}

export function plural(n: number, word: string): string {
  return `${n} ${word}${n === 1 ? "" : "s"}`;
}

/** A yield for a card. Sites often publish a bare number ("2"); on its own
 * that reads as noise, so it is labelled rather than given a unit we would be
 * guessing ("2 servings" might be 2 loaves). */
export function yieldLabel(text: string): string {
  return /^\s*[\d.,/\u00bc-\u00be\u2150-\u215e\s-]+$/.test(text) ? `Yield ${text.trim()}` : text;
}
