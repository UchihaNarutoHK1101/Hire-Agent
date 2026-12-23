import type { ButtonHTMLAttributes, ReactNode } from "react";

export function Card({
  title,
  subtitle,
  children,
  actions,
  className = "",
  padded = true,
}: {
  title?: ReactNode;
  subtitle?: ReactNode;
  children: ReactNode;
  actions?: ReactNode;
  className?: string;
  padded?: boolean;
}) {
  return (
    <section className={`rounded-xl border border-line bg-white shadow-card ${className}`}>
      {(title || actions) && (
        <div className="flex items-start justify-between gap-3 border-b border-line px-5 py-3.5">
          <div className="min-w-0">
            {title && <h2 className="text-[15px] font-semibold text-ink">{title}</h2>}
            {subtitle && <p className="mt-0.5 text-[13px] text-ink-3">{subtitle}</p>}
          </div>
          {actions && <div className="shrink-0">{actions}</div>}
        </div>
      )}
      <div className={padded ? "p-5" : ""}>{children}</div>
    </section>
  );
}

export function PageHeader({
  title,
  eyebrow,
  children,
  actions,
}: {
  title: ReactNode;
  eyebrow?: ReactNode;
  children?: ReactNode;
  actions?: ReactNode;
}) {
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
      <div className="min-w-0">
        {eyebrow && <div className="mb-1 text-[13px] font-medium text-ink-3">{eyebrow}</div>}
        <h1 className="text-2xl font-semibold tracking-tight text-ink">{title}</h1>
        {children && <div className="mt-2 flex flex-wrap items-center gap-2">{children}</div>}
      </div>
      {actions && <div className="flex items-center gap-2">{actions}</div>}
    </div>
  );
}

export function Button({
  variant = "primary",
  size = "md",
  className = "",
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: "primary" | "secondary" | "danger" | "ghost";
  size?: "sm" | "md";
}) {
  const styles = {
    primary: "bg-indigo-600 text-white shadow-sm hover:bg-indigo-700",
    secondary: "border border-line bg-white text-ink shadow-sm hover:bg-slate-50",
    danger: "bg-white text-rose-700 border border-rose-200 hover:bg-rose-50",
    ghost: "text-ink-2 hover:bg-slate-100",
  }[variant];
  const sizes = { sm: "h-8 px-3 text-[13px]", md: "h-9 px-3.5 text-sm" }[size];
  return (
    <button
      {...props}
      className={`inline-flex shrink-0 items-center justify-center gap-1.5 rounded-lg font-medium whitespace-nowrap transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-indigo-500 disabled:pointer-events-none disabled:opacity-50 ${sizes} ${styles} ${className}`}
    />
  );
}

export type Tone = "slate" | "red" | "green" | "amber" | "indigo" | "blue";

export function Badge({ children, tone = "slate" }: { children: ReactNode; tone?: Tone }) {
  const styles = {
    slate: "bg-slate-100 text-slate-700 ring-slate-200",
    red: "bg-rose-50 text-rose-700 ring-rose-200",
    green: "bg-emerald-50 text-emerald-700 ring-emerald-200",
    amber: "bg-amber-50 text-amber-800 ring-amber-200",
    indigo: "bg-indigo-50 text-indigo-700 ring-indigo-200",
    blue: "bg-sky-50 text-sky-700 ring-sky-200",
  }[tone];
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 text-xs font-medium whitespace-nowrap ring-1 ring-inset ${styles}`}
    >
      {children}
    </span>
  );
}

export function ErrorText({ error }: { error: unknown }) {
  if (!error) return null;
  const msg = error instanceof Error ? error.message : String(error);
  return (
    <p className="rounded-lg bg-rose-50 px-3 py-2 text-sm text-rose-700 ring-1 ring-rose-200 ring-inset">
      Lỗi: {msg}
    </p>
  );
}

export function Spinner({ className = "" }: { className?: string }) {
  return (
    <span
      className={`inline-block size-3.5 animate-spin rounded-full border-2 border-current border-r-transparent ${className}`}
      aria-hidden
    />
  );
}

export function Loading({ label = "Đang tải…" }: { label?: string }) {
  return (
    <p className="flex items-center gap-2 text-sm text-ink-3">
      <Spinner /> {label}
    </p>
  );
}

/** Used until a job has a threshold of its own. */
export const DEFAULT_SHORTLIST = 3.5;

/** Same cut-offs as the matcher: from the job's threshold shortlist, < 2 reject, between: a
 * person decides. */
export function scoreTone(total: number | null | undefined, shortlist = DEFAULT_SHORTLIST): Tone {
  if (total == null) return "slate";
  if (total >= shortlist) return "green";
  if (total >= 2) return "amber";
  return "red";
}

export function verdictLabel(total: number, shortlist = DEFAULT_SHORTLIST): string {
  if (total >= shortlist) return "Đạt";
  if (total >= 2) return "Phân vân";
  return "Chưa đạt";
}

const STATUS_FILL = { green: "bg-good", amber: "bg-warning", red: "bg-critical", slate: "bg-slate-300" };

/** A 0–5 score as five blocks, coloured by the verdict it leads to; the number sits beside. */
export function ScoreBlocks({ score, max = 5 }: { score: number; max?: number }) {
  const tone = scoreTone(score) as keyof typeof STATUS_FILL;
  return (
    <div className="flex items-center gap-[2px]" role="img" aria-label={`${score} trên ${max}`}>
      {Array.from({ length: max }, (_, i) => {
        const fill = Math.max(0, Math.min(1, score - i));
        return (
          <span key={i} className="relative h-2 w-6 overflow-hidden rounded-[3px] bg-slate-100">
            <span
              className={`absolute inset-y-0 left-0 ${STATUS_FILL[tone] ?? STATUS_FILL.slate}`}
              style={{ width: `${fill * 100}%` }}
            />
          </span>
        );
      })}
    </div>
  );
}

export function Initials({ name, tone = "slate" }: { name: string | null; tone?: "slate" | "red" }) {
  const letters = (name ?? "?")
    .split(/\s+/)
    .filter(Boolean)
    .slice(-2)
    .map((w) => w[0]?.toUpperCase())
    .join("");
  const styles = tone === "red" ? "bg-rose-100 text-rose-700" : "bg-indigo-50 text-indigo-700";
  return (
    <span
      className={`inline-flex size-8 shrink-0 items-center justify-center rounded-full text-xs font-semibold ${styles}`}
    >
      {letters || "?"}
    </span>
  );
}

export function Tabs<K extends string>({
  tabs,
  value,
  onChange,
}: {
  tabs: readonly (readonly [K, ReactNode])[];
  value: K;
  onChange: (k: K) => void;
}) {
  return (
    <div className="flex shrink-0 gap-1 border-b border-line" role="tablist">
      {tabs.map(([key, label]) => (
        <button
          key={key}
          role="tab"
          aria-selected={value === key}
          onClick={() => onChange(key)}
          className={`-mb-px flex shrink-0 items-center gap-1.5 border-b-2 px-3 py-2 text-sm font-medium whitespace-nowrap transition-colors ${
            value === key
              ? "border-indigo-600 text-indigo-700"
              : "border-transparent text-ink-3 hover:text-ink"
          }`}
        >
          {label}
        </button>
      ))}
    </div>
  );
}

export const inputClass =
  "w-full rounded-lg border border-line bg-white px-3 py-2 text-sm text-ink shadow-sm placeholder:text-ink-3 focus:border-indigo-400 focus:outline-none focus:ring-2 focus:ring-indigo-100";
