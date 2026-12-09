// Find a cited quote inside a source text so the source dialog can highlight it. Pure, tested in tests/web.

const DASHES = "[-‐‑‒–—−]";

// Match a quote despite typographic hyphens and quotes, spacing and thousands separators.
// Returns [start, end] offsets into `text`, or null when the quote is not there.
export function findQuote(text, quote) {
  const q = (quote || "").trim().replace(/[.\s]+$/, "");
  if (!q) return null;
  const pattern = q
    .replace(/[.*+?^${}()|[\]\\]/g, "\\$&")
    .replace(/[-‐‑‒–—−]/g, DASHES)
    .replace(/['‘’]/g, "['‘’]")
    .replace(/["“”]/g, '["“”]')
    .replace(/(\d)(?=\d)/g, "$1,?")
    .replace(/\s+/g, "\\s+");
  const match = new RegExp(pattern, "i").exec(text);
  return match ? [match.index, match.index + match[0].length] : null;
}
