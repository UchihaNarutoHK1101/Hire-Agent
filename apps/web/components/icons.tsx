// Small stroke icons (24px grid, 1.75 stroke) so the app needs no icon package.
import type { SVGProps } from "react";

function Icon({ d, ...props }: SVGProps<SVGSVGElement> & { d: string }) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={1.75}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden
      width={18}
      height={18}
      {...props}
    >
      <path d={d} />
    </svg>
  );
}

type P = SVGProps<SVGSVGElement>;
export const BriefcaseIcon = (p: P) => (
  <Icon {...p} d="M4 8h16v11H4zM9 8V6a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2M4 13h16" />
);
export const InboxIcon = (p: P) => (
  <Icon {...p} d="M4 13l2.5-7h11L20 13v5H4zM4 13h4.5l1 2h5l1-2H20" />
);
export const ChartIcon = (p: P) => <Icon {...p} d="M5 19V11M12 19V5M19 19v-6M3 19h18" />;
export const ShieldIcon = (p: P) => (
  <Icon {...p} d="M12 3l7 3v5c0 4.5-3 8-7 10-4-2-7-5.5-7-10V6zM12 8v4M12 15.5v.01" />
);
export const SearchIcon = (p: P) => <Icon {...p} d="M11 18a7 7 0 1 0 0-14 7 7 0 0 0 0 14zM20 20l-4-4" />;
export const UploadIcon = (p: P) => <Icon {...p} d="M12 16V4M7 9l5-5 5 5M5 20h14" />;
export const PlayIcon = (p: P) => <Icon {...p} d="M8 5l11 7-11 7z" />;
export const XIcon = (p: P) => <Icon {...p} d="M6 6l12 12M18 6L6 18" />;
export const UserIcon = (p: P) => (
  <Icon {...p} d="M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM4 20c1.5-3.5 4.5-5 8-5s6.5 1.5 8 5" />
);
export const InfoIcon = (p: P) => <Icon {...p} d="M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM12 11v5M12 8v.01" />;
export const CheckIcon = (p: P) => <Icon {...p} d="M5 12.5l4.5 4.5L19 7" />;
export const FileIcon = (p: P) => (
  <Icon {...p} d="M14 3H7a1 1 0 0 0-1 1v16a1 1 0 0 0 1 1h10a1 1 0 0 0 1-1V7zM14 3v4h4M9 13h6M9 17h4" />
);
export const PlugIcon = (p: P) => (
  <Icon {...p} d="M9 3v5M15 3v5M6 8h12v3a6 6 0 0 1-12 0zM12 17v4" />
);
export const PlusIcon = (p: P) => <Icon {...p} d="M12 5v14M5 12h14" />;
export const SparkIcon = (p: P) => (
  <Icon {...p} d="M12 3v4M12 17v4M3 12h4M17 12h4M6 6l2.5 2.5M15.5 15.5L18 18M6 18l2.5-2.5M15.5 8.5L18 6" />
);
export const ArrowLeftIcon = (p: P) => <Icon {...p} d="M19 12H5M11 6l-6 6 6 6" />;
