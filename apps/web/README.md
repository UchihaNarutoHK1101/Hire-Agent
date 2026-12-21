# web (Next.js dashboard)

Khởi tạo bằng `create-next-app` (Next.js 16, App Router, TypeScript, Tailwind 4, ESLint, pnpm) ở HA-01.
shadcn/ui và TanStack Query thêm ở HA-27 khi bắt đầu dựng trang.

```bash
pnpm install
pnpm dev     # http://localhost:3000
pnpm lint
pnpm build
```

Biến môi trường: `NEXT_PUBLIC_API_URL` (mặc định `http://localhost:8000`).

Trang dự kiến: `jobs`, `candidates/[id]`, `approvals`, `audit`, `metrics`.

> Next.js 16 có thay đổi API so với bản cũ: đọc `node_modules/next/dist/docs/` trước khi viết code (xem `AGENTS.md`).
