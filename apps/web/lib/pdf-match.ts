// Find quotes inside the text items pdf.js gives for a page. Whitespace is ignored on both
// sides (PDF text breaks lines and words anywhere) and case does not matter.

export type Hit = { item: number; start: number; end: number; quote: number };

export function findQuotes(items: string[], quotes: string[]): Hit[] {
  const chars: string[] = [];
  const where: [number, number][] = [];
  items.forEach((str, i) => {
    let j = 0;
    for (const ch of str) {
      if (!/\s/.test(ch)) {
        const low = ch.toLowerCase();
        chars.push(low.length === ch.length ? low : ch);
        where.push([i, j]);
      }
      j += ch.length;
    }
  });
  const text = chars.join("");
  const hits: Hit[] = [];
  quotes.forEach((quote, q) => {
    const needle = Array.from(quote.normalize("NFC").replace(/\s+/g, ""))
      .map((ch) => {
        const low = ch.toLowerCase();
        return low.length === ch.length ? low : ch;
      })
      .join("");
    if (needle.length < 4) return;
    // `text` holds one entry per character, so index into `chars`, not the joined string.
    let from = 0;
    for (;;) {
      const at = indexOfChars(chars, text, needle, from);
      if (at < 0) break;
      const len = Array.from(needle).length;
      const spans = new Map<number, [number, number]>();
      for (let k = at; k < at + len; k++) {
        const [item, pos] = where[k];
        const width = chars[k].length;
        const cur = spans.get(item);
        spans.set(item, cur ? [Math.min(cur[0], pos), Math.max(cur[1], pos + width)] : [pos, pos + width]);
      }
      spans.forEach(([start, end], item) => hits.push({ item, start, end, quote: q }));
      from = at + 1;
    }
  });
  return hits;
}

function indexOfChars(chars: string[], text: string, needle: string, from: number): number {
  // Map a code-unit offset in `text` back to a character index in `chars`.
  let unit = 0;
  for (let k = 0; k < from; k++) unit += chars[k].length;
  const found = text.indexOf(needle, unit);
  if (found < 0) return -1;
  let k = 0;
  for (let u = 0; u < found; k++) u += chars[k].length;
  return k;
}
