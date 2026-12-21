export type Segment = { text: string; mark: boolean };

/** Split `text` so each quote found in it (case-insensitive) becomes a marked segment. */
export function highlight(text: string, quotes: string[]): Segment[] {
  const ranges: [number, number][] = [];
  for (const q of quotes) {
    const words = q.trim().split(/\s+/).filter(Boolean);
    if (words.join(" ").length < 4) continue;
    // PDF text breaks lines anywhere, so any run of whitespace matches any other.
    const escaped = words.map((w) => w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
    const re = new RegExp(escaped.join("\\s+"), "gi");
    for (const m of text.matchAll(re)) {
      if (m.index !== undefined && m[0].length) ranges.push([m.index, m.index + m[0].length]);
    }
  }
  ranges.sort((a, b) => a[0] - b[0]);
  const merged: [number, number][] = [];
  for (const r of ranges) {
    const last = merged[merged.length - 1];
    if (last && r[0] <= last[1]) last[1] = Math.max(last[1], r[1]);
    else merged.push([...r]);
  }
  const out: Segment[] = [];
  let pos = 0;
  for (const [s, e] of merged) {
    if (s > pos) out.push({ text: text.slice(pos, s), mark: false });
    out.push({ text: text.slice(s, e), mark: true });
    pos = e;
  }
  if (pos < text.length) out.push({ text: text.slice(pos), mark: false });
  return out;
}
