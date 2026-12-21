"use client";

// Draws the candidate's own PDF with pdf.js, page by page, and puts highlight boxes over the
// text that matches the evidence quotes (or the suspicious spans of a flagged CV). The PDF is
// untrusted: no annotation layer, no scripts, no links; only the canvas and our own boxes.

import { useEffect, useRef, useState } from "react";
import { findQuotes } from "@/lib/pdf-match";
import { Loading } from "./ui";

type Box = { left: number; top: number; width: number; height: number; quote: number };
type Item = { str: string; transform: number[]; width: number };
type Loaded = {
  pages: { canvas: HTMLCanvasElement; width: number; height: number; items: Item[]; scale: number; transform: number[] }[];
};

const MAX_WIDTH = 880;

export function PdfView({
  data,
  quotes,
  tone = "evidence",
  focus,
}: {
  data: ArrayBuffer;
  quotes: string[];
  tone?: "evidence" | "danger";
  /** Changes when the reader picks a criterion: scroll to its first highlight. */
  focus?: string | null;
}) {
  const wrap = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  const [loaded, setLoaded] = useState<Loaded | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const el = wrap.current;
    if (!el) return;
    const ro = new ResizeObserver(([e]) => {
      const w = Math.min(MAX_WIDTH, Math.floor(e.contentRect.width / 20) * 20);
      setWidth((old) => (w > 0 && w !== old ? w : old));
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  useEffect(() => {
    if (!width) return;
    let cancelled = false;
    (async () => {
      try {
        const pdfjs = await import("pdfjs-dist");
        pdfjs.GlobalWorkerOptions.workerSrc = new URL(
          "pdfjs-dist/build/pdf.worker.min.mjs",
          import.meta.url,
        ).toString();
        // pdf.js transfers the buffer to its worker; keep ours usable for the next render.
        const task = pdfjs.getDocument({ data: data.slice(0), enableXfa: false });
        const doc = await task.promise;
        const dpr = Math.min(2, window.devicePixelRatio || 1);
        const pages: Loaded["pages"] = [];
        for (let n = 1; n <= doc.numPages; n++) {
          const page = await doc.getPage(n);
          const scale = width / page.getViewport({ scale: 1 }).width;
          const vp = page.getViewport({ scale });
          const canvas = document.createElement("canvas");
          canvas.width = Math.floor(vp.width * dpr);
          canvas.height = Math.floor(vp.height * dpr);
          canvas.style.width = `${vp.width}px`;
          canvas.style.height = `${vp.height}px`;
          canvas.style.display = "block";
          await page.render({ canvas, viewport: vp, transform: dpr !== 1 ? [dpr, 0, 0, dpr, 0, 0] : undefined }).promise;
          const text = await page.getTextContent();
          const items = text.items
            .filter((i): i is (typeof i & Item) => "str" in i)
            .map((i) => ({ str: i.str.normalize("NFC"), transform: i.transform, width: i.width }));
          pages.push({ canvas, width: vp.width, height: vp.height, items, scale, transform: vp.transform });
          if (cancelled) return;
        }
        await task.destroy();
        if (!cancelled) {
          setLoaded({ pages });
          setError(null);
        }
      } catch (e) {
        if (!cancelled) setError(e instanceof Error ? e.message : String(e));
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [data, width]);

  const pages: { boxes: Box[] }[] = (loaded?.pages ?? []).map((p) => {
    const hits = findQuotes(
      p.items.map((i) => i.str),
      quotes,
    );
    const boxes = hits.map((h) => {
      const item = p.items[h.item];
      const m = multiply(p.transform, item.transform);
      const fontHeight = Math.hypot(m[2], m[3]);
      const [e, f] = [m[4], m[5]];
      const full = item.width * p.scale;
      const len = Math.max(1, item.str.length);
      const height = Math.max(6, fontHeight * 1.25);
      return {
        left: e + (full * h.start) / len - 1,
        top: f - fontHeight * 0.95 - 1,
        width: Math.max(4, (full * (h.end - h.start)) / len) + 4,
        height,
        quote: h.quote,
      };
    });
    return { boxes };
  });

  const found = new Set(pages.flatMap((p) => p.boxes.map((b) => b.quote)));
  const missing = quotes.filter((q, i) => q.replace(/\s+/g, "").length >= 4 && !found.has(i));

  useEffect(() => {
    if (!focus || !wrap.current) return;
    const first = wrap.current.querySelector("[data-hl]");
    first?.scrollIntoView({ behavior: "smooth", block: "center" });
  }, [focus, loaded]);

  const color =
    tone === "danger"
      ? "bg-rose-500/25 ring-2 ring-rose-500"
      : "bg-amber-300/40 ring-1 ring-amber-500/70";

  return (
    <div ref={wrap} className="flex flex-col items-center gap-4">
      {error && <p className="text-sm text-rose-700">Không vẽ được PDF: {error}</p>}
      {!loaded && !error && <Loading label="Đang mở PDF…" />}
      {loaded?.pages.map((p, n) => (
        <div
          key={n}
          className="relative overflow-hidden rounded-md bg-white shadow-[0_1px_3px_rgb(16_24_40/0.12),0_0_0_1px_rgb(16_24_40/0.06)]"
          style={{ width: p.width, height: p.height }}
        >
          <CanvasMount canvas={p.canvas} />
          {pages[n]?.boxes.map((b, i) => (
            <span
              key={i}
              data-hl
              className={`pointer-events-none absolute rounded-[3px] mix-blend-multiply ${color}`}
              style={{ left: b.left, top: b.top, width: b.width, height: b.height }}
            />
          ))}
        </div>
      ))}
      {loaded && missing.length > 0 && (
        <p className="w-full text-xs text-ink-3">
          {missing.length} trích dẫn không tìm thấy vị trí trên bản PDF (thường do chữ bị tách
          dòng lạ); xem tab Văn bản trích xuất.
        </p>
      )}
    </div>
  );
}

function CanvasMount({ canvas }: { canvas: HTMLCanvasElement }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    ref.current?.replaceChildren(canvas);
  }, [canvas]);
  return <div ref={ref} />;
}

function multiply(m1: number[], m2: number[]): number[] {
  return [
    m1[0] * m2[0] + m1[2] * m2[1],
    m1[1] * m2[0] + m1[3] * m2[1],
    m1[0] * m2[2] + m1[2] * m2[3],
    m1[1] * m2[2] + m1[3] * m2[3],
    m1[0] * m2[4] + m1[2] * m2[5] + m1[4],
    m1[1] * m2[4] + m1[3] * m2[5] + m1[5],
  ];
}
