/**
 * TrojLogo — the TrojAI wordmark/logo rendered as an inline SVG of positioned rects.
 * A fixed-black silhouette layer sits behind a `var(--logo-color)` foreground layer so the mark adapts to the brand hue; accepts a `className` for sizing/color.
 * Lives in `components/brand/`; the app's logo mark (silhouette mirrored in `useAccountPreferences.ts`'s generated favicon).
 */
interface Props {
  className?: string
}

export default function TrojLogo({ className }: Props) {
  return (
    <svg
      width="96"
      height="115"
      viewBox="0 0 96 115"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      className={className}
    >
      {/* fixed brand-mark silhouette - always black, not theme-dependent (mirrored in useAccountPreferences.ts's favicon) */}
      <g fill="black">
        <rect x="34" y="32" width="22" height="22" />
        <rect x="16" y="17" width="63" height="15" />
        <rect x="56" y="48" width="23" height="50" />
        <rect x="16" y="49" width="23" height="49" />
      </g>
      <g style={{ fill: 'var(--logo-color)' }}>
        <rect x="39" y="54" width="17" height="60" />
        <rect x="79" y="23" width="16" height="61" />
        <rect x="56" y="31" width="25" height="17" />
        <rect x="55" y="32" width="26" height="15" />
        <rect x="15" y="32" width="19" height="17" />
        <rect x="23" y="0" width="49" height="17" />
        <rect x="30" y="98" width="35" height="16" />
        <rect x="9.18811" y="74" width="43.3193" height="12.773" transform="rotate(46 9.18811 74)" />
        <rect x="13.0319" y="74" width="42.4039" height="12.773" transform="rotate(45 13.0319 74)" />
        <rect x="56" y="104.984" width="42.4039" height="12.773" transform="rotate(-45 56 104.984)" />
        <rect x="54" y="101.984" width="42.4039" height="12.773" transform="rotate(-45 54 101.984)" />
        <rect x="0" y="22.8983" width="32.3831" height="8.54074" transform="rotate(-45 0 22.8983)" />
        <rect x="72.0392" y="0" width="32.3831" height="8.54074" transform="rotate(45 72.0392 0)" />
        <rect x="34.0392" y="32" width="30.9966" height="8.54074" transform="rotate(45 34.0392 32)" />
        <rect x="79" y="18" width="8" height="9" />
        <rect x="31" y="40" width="8" height="9" />
        <rect x="39" y="48" width="8" height="9" />
        <rect x="70" y="8" width="8" height="9" />
        <rect x="18" y="8" width="8" height="9" />
        <rect x="8" y="18" width="8" height="9" />
        <rect x="0" y="23" width="16" height="60" />
      </g>
    </svg>
  )
}
