import type { SVGProps } from 'react';

/**
 * One authored icon family: 24px grid, 1.5px stroke, round caps and joins.
 * Drawn here rather than borrowed so weight and terminals stay consistent with
 * the Archivo / JetBrains pairing.
 */
const PATHS: Record<string, string> = {
  investigate: 'M10.5 4.5a6 6 0 1 0 0 12 6 6 0 0 0 0-12Zm4.4 10.4L20 20',
  queue: 'M4 6h10M4 12h10M4 18h6M18 12v7M18 12l-2 2M18 12l2 2',
  seal: 'M12 3.5 14 7l4 .6-2.9 2.9.7 4L12 12.6 8.2 14.5l.7-4L6 7.6 10 7l2-3.5ZM7 16.5 6 21l6-2.4L18 21l-1-4.5',
  execution: 'M12 3.5a8.5 8.5 0 1 0 0 17 8.5 8.5 0 0 0 0-17Zm-3.6 8.7 2.4 2.4 4.8-5',
  customer: 'M4 20V6.5L12 3l8 3.5V20M9 20v-4.5h6V20M8.5 9h2M13.5 9h2M8.5 12.5h2M13.5 12.5h2',
  integrations: 'M9 3v4M15 3v4M6.5 7h11v4a5.5 5.5 0 0 1-11 0V7ZM12 16.5V21',
  observability: 'M3 12h3.2l2.1-6 3.4 12 2.4-8 1.7 4H21',
  check: 'M5 12.5 9.5 17 19 7',
  cross: 'M6.5 6.5l11 11M17.5 6.5l-11 11',
  chevron: 'M8 10l4 4 4-4',
  arrowRight: 'M4.5 12h14M13 6.5l5.5 5.5-5.5 5.5',
  arrowUpRight: 'M7 17 17 7M8.5 7H17v8.5',
  menu: 'M4 7h16M4 12h16M4 17h16',
  close: 'M6 6l12 12M18 6 6 18',
  lock: 'M7.5 10.5V8a4.5 4.5 0 0 1 9 0v2.5M5.5 10.5h13v9h-13v-9Z',
  shield: 'M12 3 5 6v5.5c0 4.2 2.9 7.4 7 9.5 4.1-2.1 7-5.3 7-9.5V6l-7-3Z',
  alert: 'M12 4.5 21 19.5H3L12 4.5ZM12 10v4M12 17h.01',
  clock: 'M12 3.5a8.5 8.5 0 1 0 0 17 8.5 8.5 0 0 0 0-17ZM12 7.5V12l3 2',
  link: 'M10 13.5a3.5 3.5 0 0 0 5 0l3-3a3.5 3.5 0 1 0-5-5l-1 1M14 10.5a3.5 3.5 0 0 0-5 0l-3 3a3.5 3.5 0 1 0 5 5l1-1',
  copy: 'M9 9V5.5h9.5V15H15M5.5 9H15v9.5H5.5V9Z',
  power: 'M12 3v8M7 6.2a7 7 0 1 0 10 0',
  refresh: 'M20 11.5A8 8 0 0 1 6.2 17.3M20 11.5V5m0 6.5h-6.5M4 12.5a8 8 0 0 1 13.8-5.8M4 12.5V19m0-6.5h6.5',
  bell: 'M6 9a6 6 0 1 1 12 0c0 3.2.7 5 1.6 6H4.4C5.3 14 6 12.2 6 9ZM10 18.5a2 2 0 0 0 4 0',
};

export type IconName = keyof typeof PATHS;

export function Icon({
  name,
  size = 16,
  ...rest
}: { name: IconName | string; size?: number } & Omit<SVGProps<SVGSVGElement>, 'name'>) {
  const path = PATHS[name as string] ?? PATHS.alert;
  return (
    <svg
      viewBox="0 0 24 24"
      width={size}
      height={size}
      fill="none"
      stroke="currentColor"
      strokeWidth={1.5}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
      {...rest}
    >
      <path d={path} />
    </svg>
  );
}
