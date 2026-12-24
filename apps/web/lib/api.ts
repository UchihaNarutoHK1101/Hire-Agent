// Typed client for the HireAgent API. Every value from the API, CV text above all, is
// rendered as React text, never as HTML.

export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export type Criterion = {
  name: string;
  description: string;
  weight: number;
  must_have: boolean;
};

export type Job = {
  id: string;
  title: string;
  jd_text: string;
  status: string;
  rubric: Criterion[];
  /** Total a CV needs to be shortlisted. */
  shortlist_threshold: number;
  created_at: string;
  counts: Record<string, number>;
};

export type ApplicationRow = {
  id: string;
  candidate_id: string;
  name: string | null;
  file: string | null;
  stage: string;
  total: number | null;
  /** The one in force when this CV was scored. */
  shortlist_threshold: number | null;
  injection_flag: boolean;
  /** The approval this CV is waiting on, if any (e.g. review_flagged). */
  pending_action: string | null;
};

export type CriterionScore = {
  score: number;
  evidence: string[];
  reasoning: string;
  evidence_valid: boolean;
  /** Missing on scores made before this check existed. */
  warnings?: EvidenceWarning[];
};

export type EvidenceWarning = "short_quote" | "skill_not_quoted" | "suspect_text";

export const EVIDENCE_WARNING: Record<EvidenceWarning, string> = {
  short_quote: "Điểm cao nhưng trích dẫn quá ngắn.",
  skill_not_quoted: "Lý do nhắc tới kỹ năng không có trong CV.",
  suspect_text: "Trích dẫn nằm trong đoạn bị nghi gian lận.",
};

export type Signal = {
  source: string;
  name: string;
  score: number;
  span: string;
  /** What the span says once zero-width characters, look-alike letters, base64... are undone. */
  decoded?: string | null;
};

export type ApplicationDetail = {
  id: string;
  job_id: string;
  job_title: string;
  stage: string;
  file: string | null;
  candidate: {
    name: string | null;
    email: string | null;
    phone: string | null;
    parsed: Record<string, unknown>;
  };
  raw_text: string | null;
  injection_flag: boolean;
  injection: {
    is_attack: boolean;
    score: number;
    decided_by: string;
    reason?: string;
    signals?: Signal[];
  } | null;
  rubric: Criterion[];
  score: {
    total: number;
    shortlist_threshold: number;
    per_criterion: Record<string, CriterionScore>;
    model: string;
    prompt_version: string;
    bias_check: BiasCheck | null;
    created_at: string;
  } | null;
  /** What the reviewer corrected; the Matcher sees it when it scores similar CVs. */
  example: {
    scores: Record<string, number>;
    verdict: "shortlist" | "reject" | null;
    reason: string | null;
    reviewer: string;
  } | null;
  /** For the interviewer only; never part of an email. */
  interview_questions: { criterion: string; question: string }[];
  drafts: { id: string; kind: string; subject: string; body: string; status: string }[];
  approvals: {
    id: string;
    action_type: string;
    status: string;
    reviewer: string | null;
    decided_at: string | null;
  }[];
  audit: { ts: string; actor: string; action: string; output: Record<string, unknown> | null }[];
};

export type Slot = { start: string; end: string };

export type Approval = {
  id: string;
  application_id: string;
  action_type: "send_invite" | "send_reject" | "confirm_slot" | "send_confirmation" | "review_flagged" | "review_score" | string;
  status: string;
  payload: {
    route?: string | null;
    match?: {
      total: number;
      recommendation: string;
      /** Missing on approvals made before thresholds could change: 3.5. */
      shortlist_threshold?: number;
      scores: { criterion: string; score: number }[];
      /** Must-have criteria whose score looks higher than their evidence. */
      weak_evidence?: string[];
      /** Second scoring of a CV close to the threshold. */
      recheck?: { total: number; recommendation: string; unstable: boolean } | null;
    } | null;
    /** The reviewer's scores from an earlier step of the same CV. */
    reviewer_scores?: Record<string, number> | null;
    bias?: BiasCheck | null;
    injection?: { is_attack: boolean; score: number; reason?: string; spans?: string[] } | null;
    draft?: { kind: string; to: string | null; subject: string; body: string } | null;
    draft_id?: string | null;
    slots?: Slot[] | null;
    /** Why this item is back in the queue, e.g. the email could not be sent. */
    notice?: string | null;
  };
  reviewer: string | null;
  decided_at: string | null;
  candidate_name: string | null;
  job_title: string | null;
  file?: string | null;
};

export type Decision = {
  status: "approved" | "rejected" | "edited";
  reviewer: string;
  comment?: string;
  choice?: "shortlist" | "reject" | "clear" | "rewrite" | "new_slots" | "close" | "skip";
  subject?: string;
  body?: string;
  slot_index?: number;
  /** Only the criteria whose score the reviewer changed. */
  scores?: Record<string, number>;
  /** With "rejected" on send_*: the AI's conclusion is wrong. Needs a comment. */
  wrong_conclusion?: boolean;
};

export type Calibration = {
  threshold: number;
  default: number;
  min_labels: number;
  /** Null until there are enough labels of both kinds. */
  suggested: number | null;
  labelled: number;
  matched_now: number;
  matched_default: number;
  matched_suggested: number | null;
  /** Each label predicted by a threshold chosen without it. */
  matched_unseen: number | null;
  levels: { threshold: number; passed: number; matched: number }[];
  cvs: {
    application_id: string;
    name: string | null;
    file: string | null;
    total: number;
    /** A must-have under 2: not shortlisted at any threshold. */
    weak_must: boolean;
    label: boolean | null;
  }[];
  /** Scored with other criteria than the rubric has now, so not comparable. */
  outdated: number;
};

export type QueueStatus = {
  job_id: string;
  waiting: number;
  queued: number;
  running: number;
  queued_ids: string[];
  /** Unfinished CVs that are not in the queue: "Chấm N CV" picks these up. */
  waiting_ids: string[];
};

export type LlmHealth = {
  provider: string;
  url?: string;
  reachable: boolean;
  models: string[];
  missing: string[];
  error?: string;
};

export type BiasCheck = {
  checks: {
    trait: "gender" | "school" | "name";
    /** Nothing in the text the Matcher read shows this trait. */
    protected: boolean;
    leaked: string[];
    totals: Record<string, number>;
    gap: number;
    recommendation_changed: boolean;
    warning: boolean;
  }[];
  noise: number | null;
};

export const TRAIT_LABEL: Record<string, string> = {
  gender: "Giới tính",
  school: "Trường học",
  name: "Tên",
};

export type Metrics = {
  applications: number;
  by_stage: Record<string, number>;
  approvals: Record<string, number>;
  injection_flagged: number;
  bias: { checked: number; protected: number; warnings: number; mean_gap: number | null };
  avg_score: number | null;
  edit_rate: number | null;
  jobs: number;
};

export type SearchHit = {
  candidate_id: string;
  name: string | null;
  /** Verbatim passages of the anonymised CV that matched. */
  passages: { text: string; similarity: number | null }[];
  applications: { id: string; job_id: string; job_title: string; stage: string }[];
};

export type SearchResult = {
  mode: "hybrid" | "vector" | "keyword";
  problem: string | null;
  indexed: number;
  hits: SearchHit[];
};

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

/** fetch, but a server that cannot be reached gets a message the reviewer can act on
 * instead of the browser's bare "Failed to fetch". */
async function call(path: string, init?: RequestInit): Promise<Response> {
  try {
    return await fetch(`${API_URL}${path}`, init);
  } catch {
    throw new ApiError(0, `Không kết nối được máy chủ API (${API_URL}). Kiểm tra docker compose (container api) đang chạy.`);
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await call(path, init);
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = await res.json();
      detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
    } catch {}
    throw new ApiError(res.status, detail);
  }
  return res.json() as Promise<T>;
}

const json = (method: string, body: unknown): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export const api = {
  jobs: () => request<Job[]>("/jobs"),
  job: (id: string) => request<Job>(`/jobs/${id}`),
  createJob: (title: string, jd_text: string) =>
    request<Job>("/jobs", json("POST", { title, jd_text })),
  saveRubric: (id: string, criteria: Criterion[], editor: string) =>
    request<Job>(`/jobs/${id}/rubric`, json("PUT", { criteria, editor })),
  generateRubric: (id: string) =>
    request<Job>(`/jobs/${id}/rubric/generate`, { method: "POST" }),
  threshold: (jobId: string) => request<Calibration>(`/jobs/${jobId}/threshold`),
  saveLabel: (jobId: string, applicationId: string, interview: boolean | null, editor: string) =>
    request<Calibration>(`/jobs/${jobId}/labels/${applicationId}`, json("PUT", { interview, editor })),
  saveThreshold: (jobId: string, value: number | null, editor: string) =>
    request<Calibration>(`/jobs/${jobId}/threshold`, json("PUT", { value, editor })),
  applications: (jobId: string) => request<ApplicationRow[]>(`/jobs/${jobId}/applications`),
  upload: (jobId: string, files: File[]) => {
    const form = new FormData();
    files.forEach((f) => form.append("files", f));
    return request<{ queued: string[]; duplicates: number; files: string[] }>(
      `/jobs/${jobId}/upload`,
      { method: "POST", body: form },
    );
  },
  screenPending: (jobId: string) =>
    request<{ pending: number; queued: number }>(`/jobs/${jobId}/screen-pending`, {
      method: "POST",
    }),
  queue: (jobId: string) => request<QueueStatus>(`/jobs/${jobId}/queue`),
  application: (id: string) => request<ApplicationDetail>(`/applications/${id}`),
  /** The candidate's original PDF, fetched as bytes and drawn with pdf.js. */
  file: async (id: string) => {
    const res = await call(`/applications/${id}/file`);
    if (!res.ok) throw new ApiError(res.status, res.status === 404 ? "Không tìm thấy file PDF" : res.statusText);
    return res.arrayBuffer();
  },
  approvals: (status = "pending") => request<Approval[]>(`/approvals?status=${status}`),
  decide: (id: string, d: Decision) =>
    request<{ outcome: string | null; next_action: string | null }>(
      `/approvals/${id}/decision`,
      json("POST", d),
    ),
  search: (q: string, jobId?: string) =>
    request<SearchResult>(`/search?${new URLSearchParams({ q, ...(jobId && { job_id: jobId }) })}`),
  metrics: () => request<Metrics>("/metrics"),
  llmHealth: () => request<LlmHealth>("/health/llm"),
};

export const STAGES = ["new", "parsed", "scored", "shortlisted", "scheduled", "rejected", "hired"];

export const STAGE_LABEL: Record<string, string> = {
  new: "Chưa chấm",
  parsed: "Đã đọc",
  scored: "Đã chấm",
  shortlisted: "Shortlist",
  scheduled: "Đã hẹn",
  rejected: "Từ chối",
  hired: "Nhận",
};

export const ACTION_LABEL: Record<string, string> = {
  send_invite: "Gửi thư mời phỏng vấn",
  send_reject: "Gửi thư từ chối",
  send_confirmation: "Gửi thư xác nhận lịch phỏng vấn",
  confirm_slot: "Chờ ứng viên chọn giờ phỏng vấn",
  review_flagged: "CV nghi tấn công (prompt injection)",
  review_score: "Cần bạn xem điểm",
};
