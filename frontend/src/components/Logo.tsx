export function Logo({ size = 28 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden className="logo">
      <defs>
        <linearGradient id="op-g" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="var(--accent-hi)" />
          <stop offset="1" stopColor="var(--accent)" />
        </linearGradient>
      </defs>
      <rect width="32" height="32" rx="9" fill="url(#op-g)" />
      <path
        d="M9 11h6a3 3 0 0 1 3 3v0a3 3 0 0 0 3 3h2"
        fill="none"
        stroke="#fff"
        strokeWidth="2.4"
        strokeLinecap="round"
      />
      <path
        d="M9 21h6a3 3 0 0 0 3-3"
        fill="none"
        stroke="#fff"
        strokeOpacity=".65"
        strokeWidth="2.4"
        strokeLinecap="round"
      />
      <circle cx="9" cy="11" r="2.1" fill="#fff" />
      <circle cx="9" cy="21" r="2.1" fill="#fff" fillOpacity=".8" />
      <circle cx="23" cy="17" r="2.6" fill="#fff" />
    </svg>
  );
}
