"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ACTION_LABEL, ApiError, api, TRAIT_LABEL, type Approval, type Decision } from "@/lib/api";
import { useReviewer } from "@/lib/reviewer";
import { ShieldIcon } from "@/components/icons";
import { usePendingApprovals } from "@/components/nav";
import { useLlmDown } from "@/components/llm-status";
import {
  Badge,
  Button,
  Card,
  DEFAULT_SHORTLIST,
  ErrorText,
  inputClass,
  Loading,
  PageHeader,
  scoreTone,
  Spinner,
  verdictLabel,
} from "@/components/ui";

// The email states Vietnam time, so show the same hours whatever the reviewer's own time zone.
const TZ = { timeZone: "Asia/Ho_Chi_Minh" };

function fmtSlot(s: { start: string; end: string }) {
  const day = new Date(s.start).toLocaleDateString("vi-VN", { ...TZ, weekday: "short", day: "2-digit", month: "2-digit" });
  const [from, to] = [s.start, s.end].map((t) =>
    new Date(t).toLocaleTimeString("vi-VN", { ...TZ, hour: "2-digit", minute: "2-digit" }),
  );
  return `${day} ${from}–${to}`;
}

function ApprovalCard({ a }: { a: Approval }) {
  const qc = useQueryClient();
  const reviewer = useReviewer();
  const draft = a.payload.draft;
  const [subject, setSubject] = useState(draft?.subject ?? "");
  const [body, setBody] = useState(draft?.body ?? "");
  const [slot, setSlot] = useState<number | null>(null);
  const [comment, setComment] = useState("");
  const aiScores = Object.fromEntries(a.payload.match?.scores?.map((s) => [s.criterion, s.score]) ?? []);
  const startScores = a.payload.reviewer_scores ?? aiScores;
  const [scores, setScores] = useState(startScores);
  const changed = Object.fromEntries(Object.entries(scores).filter(([name, s]) => s !== startScores[name]));
  // The note then says why the scores changed, which must not reach the Writer's prompt.
  const rescored = Object.keys(changed).length > 0;
  // After the invitation went out only the slot and the confirmation are left to decide.
  const invited = a.action_type === "confirm_slot" || a.action_type === "send_confirmation";
  // A CV the Guard flagged is never an example, so correcting its scores would teach nothing.
  const canTeach = Object.keys(startScores).length > 0 && !a.payload.injection?.is_attack && !invited;
  const decide = useMutation({
    mutationFn: (d: Omit<Decision, "reviewer">) =>
      api.decide(a.id, { ...d, reviewer, scores: Object.keys(changed).length ? changed : undefined }),
    onSettled: (_data, error) => {
      // 409: someone (or an earlier click) already decided it; reload so the card goes away.
      if (error && !(error instanceof ApiError && error.status === 409)) return;
      qc.invalidateQueries({ queryKey: ["approvals"] });
      qc.invalidateQueries({ queryKey: ["application", a.application_id] });
      qc.invalidateQueries({ queryKey: ["applications"] });
      qc.invalidateQueries({ queryKey: ["queue"] });
    },
  });
  const cut = a.payload.match?.shortlist_threshold ?? DEFAULT_SHORTLIST;
  const weak = a.payload.match?.weak_evidence ?? [];
  const recheck = a.payload.match?.recheck;
  const isSend = a.action_type.startsWith("send_");
  const isInvite = a.action_type === "send_invite";
  const isReply = a.action_type === "confirm_slot";
  const isConfirmation = a.action_type === "send_confirmation";
  const slots = a.payload.slots ?? [];
  const edited = draft != null && (subject !== draft.subject || body !== draft.body);
  const noReviewer = !reviewer.trim();
  const busy = decide.isPending || noReviewer;
  const flagged = a.action_type === "review_flagged";
  // Any choice but approving or closing goes on to parse, score or draft an email with the LLM.
  const llmDown = useLlmDown();
  const needsLlm = busy || llmDown;
  const biased = a.payload.bias?.checks.filter((c) => c.warning) ?? [];
  const note = comment || undefined;

  return (
    <Card
      className={flagged ? "border-rose-200" : ""}
      title={
        <span className="flex items-center gap-2">
          {flagged && <ShieldIcon className="text-rose-600" />}
          {a.candidate_name ?? a.file ?? "Ứng viên chưa rõ tên"}
        </span>
      }
      subtitle={`${ACTION_LABEL[a.action_type] ?? a.action_type}${a.job_title ? ` · ${a.job_title}` : ""}`}
      actions={
        <Link href={`/applications/${a.application_id}`} className="text-[13px] font-medium whitespace-nowrap text-indigo-700 hover:underline">
          Xem CV
        </Link>
      }
    >
      <div className="mb-3 flex flex-wrap gap-2 text-sm">
        {a.payload.match && (
          <Badge tone={scoreTone(a.payload.match.total, cut)}>
            {a.payload.match.total.toFixed(2)} / 5 · {verdictLabel(a.payload.match.total, cut)}
          </Badge>
        )}
        {a.payload.injection && a.action_type === "review_flagged" && (
          <Badge tone="red">mức nghi ngờ {Math.round(a.payload.injection.score * 100)}%</Badge>
        )}
      </div>

      {a.payload.notice && (
        <p className="mb-3 rounded-lg bg-amber-50 px-3 py-2 text-sm break-words text-amber-900 ring-1 ring-amber-200 ring-inset">
          {a.payload.notice}
        </p>
      )}
      {a.action_type === "review_flagged" && (
        <p className="mb-3 rounded-lg bg-rose-50 px-3 py-2 text-sm text-rose-900 ring-1 ring-rose-200 ring-inset">
          CV có dấu hiệu tấn công prompt injection{a.payload.injection?.reason ? `: ${a.payload.injection.reason}` : ""}. Hệ
          thống đã dừng, chưa LLM nào đọc CV. Xem CV rồi chọn: báo nhầm thì <b>Bỏ cờ, chấm tiếp</b>; đúng là tấn
          công thì <b>Loại, không gửi email</b> (CV chuyển sang cột Từ chối) hoặc soạn thư từ chối để duyệt sau.
        </p>
      )}
      {biased.length > 0 && (
        <p className="mb-3 rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-900 ring-1 ring-amber-200 ring-inset">
          Điểm có thể bị ảnh hưởng bởi {biased.map((c) => (TRAIT_LABEL[c.trait] ?? c.trait).toLowerCase()).join(", ")}: chấm
          lại với hồ sơ hoán đổi thì lệch tới {Math.max(...biased.map((c) => c.gap)).toFixed(2)} điểm. Hãy đọc CV trước khi quyết
          định.
        </p>
      )}
      {recheck?.unstable && (
        <p className="mb-3 rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-900 ring-1 ring-amber-200 ring-inset">
          Điểm không ổn định: AI chấm hai lần ra <b>{a.payload.match!.total.toFixed(2)}</b> và{" "}
          <b>{recheck.total.toFixed(2)}</b>. Hãy đọc CV rồi tự quyết định.
        </p>
      )}
      {weak.length > 0 && (
        <p className="mb-3 rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-900 ring-1 ring-amber-200 ring-inset">
          Điểm có thể cao hơn bằng chứng ở tiêu chí bắt buộc: <b>{weak.join(", ")}</b>. Mở CV để xem lý do và trích dẫn
          trước khi quyết định.
        </p>
      )}
      {a.action_type === "review_score" && weak.length === 0 && !recheck?.unstable && (
        <p className="mb-3 text-sm text-ink-2">Điểm ở vùng phân vân (2 đến dưới {cut.toFixed(1)}, hoặc thiếu tiêu chí bắt buộc). Chọn mời phỏng vấn hoặc từ chối.</p>
      )}

      {isSend && draft && (
        <div className="flex flex-col gap-2">
          <div className="text-sm text-ink-3">Tới: {draft.to ?? "(chưa có email)"}</div>
          <input value={subject} onChange={(e) => setSubject(e.target.value)} className={inputClass} />
          <textarea value={body} onChange={(e) => setBody(e.target.value)} rows={8} className={inputClass} />
          {isInvite && (
            <p className="text-sm text-ink-2">
              {slots.length > 0
                ? `Mời chọn một trong: ${slots.map(fmtSlot).join("; ")}. Lịch chỉ được tạo sau khi ứng viên trả lời.`
                : "Không còn khung giờ trống nên chưa gửi được thư mời. Bấm Đổi khung giờ để tìm lại khi lịch đã trống."}
            </p>
          )}
          {isConfirmation && slots.length > 0 && (
            <p className="text-sm text-ink-2">Lịch đã tạo: {fmtSlot(slots[0])}.</p>
          )}
        </div>
      )}
      {isReply && (
        <fieldset className="text-sm">
          <legend className="mb-2 text-ink-2">
            Thư mời đã được duyệt gửi tới {draft?.to ?? "ứng viên"}. Khi có trả lời, chọn giờ ứng viên muốn:
          </legend>
          <div className="flex flex-col gap-1.5">
            {slots.map((s, i) => (
              <label key={i} className="flex cursor-pointer items-center gap-2 rounded-lg border border-line px-3 py-2 hover:bg-slate-50">
                <input type="radio" name={`slot-${a.id}`} checked={slot === i} onChange={() => setSlot(i)} />
                {fmtSlot(s)}
              </label>
            ))}
          </div>
        </fieldset>
      )}

      {canTeach && (
        <ScoreEditor
          ai={aiScores}
          scores={scores}
          changed={Object.keys(changed).length}
          onChange={(name, score) => setScores({ ...scores, [name]: score })}
        />
      )}

      <input
        value={comment}
        onChange={(e) => setComment(e.target.value)}
        placeholder={
          Object.keys(changed).length
            ? "Vì sao bạn chấm khác? (nên ghi, AI sẽ đọc)"
            : isSend && canTeach
              ? "Ghi chú: điều cần sửa trong thư, hoặc vì sao AI kết luận sai"
              : "Ghi chú (tuỳ chọn)"
        }
        className={`${inputClass} mt-3`}
      />

      <div className="mt-3 flex flex-wrap items-center gap-2">
        {isSend && (
          <Button
            disabled={busy || (isInvite && slots.length === 0)}
            onClick={() =>
              decide.mutate(
                edited
                  ? { status: "edited", subject, body, comment: note }
                  : { status: "approved", comment: note },
              )
            }
          >
            {edited ? "Duyệt bản đã sửa và gửi" : "Duyệt và gửi"}
          </Button>
        )}
        {flagged && (
          <Button disabled={needsLlm} onClick={() => decide.mutate({ status: "approved", choice: "clear", comment: note })}>
            Bỏ cờ, chấm tiếp
          </Button>
        )}
        {a.action_type === "review_score" && (
          <Button disabled={needsLlm} onClick={() => decide.mutate({ status: "approved", choice: "shortlist", comment: note })}>
            Mời phỏng vấn
          </Button>
        )}
        {!isSend && !isReply && (
          <Button
            variant="secondary"
            disabled={needsLlm}
            onClick={() => decide.mutate({ status: "approved", choice: "reject", comment: note })}
          >
            Từ chối, soạn thư từ chối
          </Button>
        )}
        {flagged && (
          <Button variant="danger" disabled={busy} onClick={() => decide.mutate({ status: "rejected", comment: note })}>
            Loại, không gửi email
          </Button>
        )}
        {isReply && (
          <Button
            disabled={busy || slot == null}
            onClick={() => slot != null && decide.mutate({ status: "approved", slot_index: slot, comment: note })}
          >
            Xác nhận và tạo lịch
          </Button>
        )}
        {isConfirmation && (
          <Button
            variant="secondary"
            disabled={busy}
            onClick={() => decide.mutate({ status: "rejected", choice: "skip", comment: note })}
          >
            Không gửi, giữ lịch
          </Button>
        )}
        {isSend && !isConfirmation && (
          <Button
            variant="secondary"
            disabled={needsLlm || rescored || !comment.trim()}
            title={
              rescored
                ? "Ghi chú đang là lý do sửa điểm, không đưa vào thư được. Trả điểm về như cũ để soạn lại thư."
                : comment.trim()
                  ? undefined
                  : "Ghi điều cần sửa vào ô ghi chú trước"
            }
            onClick={() => decide.mutate({ status: "rejected", choice: "rewrite", comment: note })}
          >
            Soạn lại theo ghi chú
          </Button>
        )}
        {(isInvite || isReply) && (
          <Button
            variant="secondary"
            disabled={needsLlm}
            onClick={() => decide.mutate({ status: "rejected", choice: "new_slots", comment: note })}
          >
            {isReply ? "Không hợp giờ nào, mời giờ khác" : "Đổi khung giờ"}
          </Button>
        )}
        {a.action_type === "send_reject" && a.payload.match && (
          <Button
            variant="secondary"
            disabled={needsLlm}
            onClick={() => decide.mutate({ status: "rejected", choice: "shortlist", comment: note })}
          >
            Chuyển sang mời phỏng vấn
          </Button>
        )}
        {isInvite && (
          <Button
            variant="danger"
            disabled={needsLlm}
            onClick={() => decide.mutate({ status: "rejected", choice: "reject", comment: note })}
          >
            Loại, soạn thư từ chối
          </Button>
        )}
        {(isReply || a.action_type === "send_reject") && (
          <Button
            variant="danger"
            disabled={busy}
            onClick={() => decide.mutate({ status: "rejected", choice: "close", comment: note })}
          >
            {isReply ? "Ứng viên rút hoặc không trả lời" : "Loại, không gửi thư"}
          </Button>
        )}
        {isSend && canTeach && (
          <Button
            variant="ghost"
            disabled={needsLlm || !comment.trim()}
            title={comment.trim() ? undefined : "Ghi vì sao AI kết luận sai vào ô ghi chú trước"}
            onClick={() =>
              decide.mutate({
                status: "rejected",
                choice: isInvite ? "reject" : "shortlist",
                wrong_conclusion: true,
                comment: note,
              })
            }
          >
            {isInvite ? "AI kết luận sai, chuyển sang từ chối" : "AI kết luận sai, chuyển sang mời"}
          </Button>
        )}
        {decide.isPending && <Spinner />}
        {noReviewer && <span className="text-sm text-amber-700">Nhập tên người duyệt ở góc dưới bên trái trước.</span>}
        {llmDown && !isConfirmation && !noReviewer && (
          <span className="text-sm text-amber-700">Mở Ollama để chấm tiếp hoặc soạn thư.</span>
        )}
        <ErrorText error={decide.error} />
      </div>
    </Card>
  );
}

function ScoreEditor({
  ai,
  scores,
  changed,
  onChange,
}: {
  ai: Record<string, number>;
  scores: Record<string, number>;
  changed: number;
  onChange: (criterion: string, score: number) => void;
}) {
  return (
    <details className="mt-3 rounded-lg border border-line">
      <summary className="cursor-pointer px-3 py-2 text-sm font-medium">
        Sửa điểm từng tiêu chí{changed > 0 && <span className="text-indigo-700"> · đã sửa {changed}</span>}
      </summary>
      <ul className="divide-y divide-line border-t border-line text-sm">
        {Object.entries(scores).map(([name, score]) => (
          <li key={name} className="flex items-center gap-3 px-3 py-2">
            <span className="min-w-0 flex-1">{name}</span>
            {score !== ai[name] && <span className="shrink-0 text-xs text-ink-3">AI chấm {ai[name]}</span>}
            <select
              aria-label={`Điểm cho ${name}`}
              value={score}
              onChange={(e) => onChange(name, Number(e.target.value))}
              className="shrink-0 rounded-lg border border-line px-2 py-1 tabular-nums"
            >
              {[0, 1, 2, 3, 4, 5].map((n) => (
                <option key={n} value={n}>
                  {n}
                </option>
              ))}
            </select>
          </li>
        ))}
      </ul>
      <p className="border-t border-line px-3 py-2 text-xs leading-relaxed text-ink-3">
        Điểm bạn sửa được lưu khi bạn bấm một nút quyết định bên dưới, làm ví dụ để AI chấm các CV giống CV này
        trong cùng vị trí. Điểm của AI và email này không đổi theo.
      </p>
    </details>
  );
}

const STATUSES = [
  ["pending", "Đang chờ"],
  ["approved", "Đã duyệt"],
  ["edited", "Đã sửa và duyệt"],
  ["rejected", "Không duyệt"],
] as const;

export function ApprovalsView() {
  const params = useSearchParams();
  const router = useRouter();
  const onlyFlagged = params.get("loai") === "gan-co";
  const [status, setStatus] = useState("pending");
  const pending = usePendingApprovals();
  const other = useQuery({
    queryKey: ["approvals", status],
    queryFn: () => api.approvals(status),
    enabled: status !== "pending",
  });
  const q = status === "pending" ? pending : other;
  const all = q.data ?? [];
  const rows = onlyFlagged ? all.filter((a) => a.action_type === "review_flagged") : all;
  // Attacks first: they block a CV until someone looks.
  const sorted = [...rows].sort(
    (a, b) => Number(b.action_type === "review_flagged") - Number(a.action_type === "review_flagged"),
  );
  return (
    <>
      <PageHeader title="Hàng chờ duyệt" eyebrow="Người duyệt">
        <span className="text-sm text-ink-3">
          Không email hay lịch hẹn nào được gửi trước khi bạn duyệt ở đây. Gmail chỉ tạo bản nháp.
        </span>
      </PageHeader>
      <div className="mb-5 flex flex-wrap items-center gap-2">
        {STATUSES.map(([key, label]) => (
          <button
            key={key}
            onClick={() => setStatus(key)}
            className={`rounded-full px-3 py-1 text-[13px] font-medium ring-1 ring-inset ${
              status === key ? "bg-indigo-600 text-white ring-indigo-600" : "bg-white text-ink-2 ring-line hover:bg-slate-50"
            }`}
          >
            {label}
          </button>
        ))}
        <span className="mx-1 h-5 w-px bg-line" />
        <button
          onClick={() => router.replace(onlyFlagged ? "/approvals" : "/approvals?loai=gan-co")}
          className={`flex items-center gap-1.5 rounded-full px-3 py-1 text-[13px] font-medium ring-1 ring-inset ${
            onlyFlagged ? "bg-rose-600 text-white ring-rose-600" : "bg-white text-rose-700 ring-rose-200 hover:bg-rose-50"
          }`}
        >
          <ShieldIcon width={14} height={14} /> Chỉ CV nghi tấn công
        </button>
      </div>
      <ErrorText error={q.error} />
      {q.isPending && <Loading />}
      {q.data && sorted.length === 0 && (
        <Card>
          <p className="text-sm text-ink-2">
            {status === "pending" ? "Không có mục nào đang chờ bạn duyệt." : "Không có mục nào."}
          </p>
          {status === "pending" && (
            <p className="mt-1 text-[13px] text-ink-3">
              Mục đã quyết định nằm ở các tab bên trên. CV đang chấm sẽ hiện ở đây khi tới bước cần người duyệt
              (CV nghi tấn công, điểm phân vân, hoặc email trước khi gửi). CV bị dừng giữa chừng được chấm tiếp
              bằng nút <b>Chấm N CV</b> trong trang vị trí tuyển dụng.
            </p>
          )}
        </Card>
      )}
      {status === "pending" ? (
        <div className="grid gap-4 xl:grid-cols-2">
          {sorted.map((a) => (
            <ApprovalCard key={a.id} a={a} />
          ))}
        </div>
      ) : (
        sorted.length > 0 && (
          <Card padded={false}>
            <ul className="divide-y divide-line text-sm">
              {sorted.map((a) => (
                <li key={a.id} className="flex items-center gap-3 px-5 py-3">
                  <Link href={`/applications/${a.application_id}`} className="font-medium hover:text-indigo-700">
                    {a.candidate_name ?? a.file ?? "Ứng viên"}
                  </Link>
                  <span className="text-ink-3">{ACTION_LABEL[a.action_type] ?? a.action_type}</span>
                  <span className="ml-auto text-ink-3">
                    {a.reviewer} · {a.decided_at ? new Date(a.decided_at).toLocaleString("vi-VN") : ""}
                  </span>
                </li>
              ))}
            </ul>
          </Card>
        )
      )}
    </>
  );
}
