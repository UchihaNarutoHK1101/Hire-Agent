"use client";

import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { useHydrated } from "@/lib/hydrated";
import { PlugIcon } from "./icons";

/** Shared by the banner and the buttons that need the LLM. */
export function useLlmHealth() {
  return useQuery({
    queryKey: ["llm-health"],
    queryFn: api.llmHealth,
    refetchInterval: (q) => (q.state.data && !q.state.data.reachable ? 5_000 : 30_000),
    retry: false,
  });
}

/** True only when we know the LLM cannot be used (unknown counts as usable). */
export function useLlmDown(): boolean {
  const h = useLlmHealth().data;
  return !!h && (!h.reachable || h.missing.length > 0);
}

/** Shown on every page while Ollama is off or a model is missing: nothing that needs the
 * LLM (screening, drafting emails) can run until it is fixed. */
export function LlmBanner() {
  const hydrated = useHydrated();
  const h = useLlmHealth().data;
  if (!hydrated || !h || (h.reachable && !h.missing.length)) return null;
  return (
    <div
      role="status"
      className="mb-5 flex items-start gap-3 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-950"
    >
      <span className="mt-0.5 flex size-8 shrink-0 items-center justify-center rounded-full bg-amber-100 text-amber-700">
        <PlugIcon width={16} height={16} />
      </span>
      {!h.reachable ? (
        <div className="min-w-0">
          <b className="font-semibold">Chưa kết nối được Ollama</b>
          <span className="text-amber-900"> ({h.url})</span>. Trong lúc này hệ thống không chấm CV hay soạn
          thư được; các nút cần AI sẽ bị khoá.
          <span className="mt-1 block text-[13px] text-amber-900">
            Mở app Ollama hoặc chạy <code className="rounded bg-amber-100 px-1 font-mono">ollama serve</code> trên
            máy. Banner tự tắt khi kết nối lại, sau đó bấm <b>Chấm N CV</b> để chấm tiếp các CV bị dừng.
          </span>
        </div>
      ) : (
        <div className="min-w-0">
          <b className="font-semibold">Ollama chưa có model {h.missing.join(", ")}.</b>
          <span className="mt-1 block text-[13px] text-amber-900">
            Chạy <code className="rounded bg-amber-100 px-1 font-mono">ollama pull {h.missing[0]}</code> trên máy
            rồi đợi tải xong.
          </span>
        </div>
      )}
    </div>
  );
}
