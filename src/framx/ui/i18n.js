// Load just the active dictionary. The draft and geometry helpers also run in Node.
export const language = globalThis.document?.documentElement.lang === "zh-Hans" ? "zh" : "en";
const url = new URL(`./${language}.json`, import.meta.url);
const messages = url.protocol === "file:"
  ? (await import(url.href, { with: { type: "json" } })).default
  : await fetch(url).then(response => response.json());

// Arguments are opaque. A filename, subtitle or user brief is never a lookup key.
export function tx(key, ...values) {
  const text = messages[key];
  if (text === undefined) throw new Error(`Missing UI message ${key}`);
  return values.length ? text.replace(/\{(\d+)\}/g, (_, i) => String(values[i])) : text;
}
