import { useTranslation } from "react-i18next";
import type { StationState } from "./stations";

/** An animated robot (SVG). The colour is the agent's avatar colour; the state is also written as text next to it. */
export function Robot({ color, state, size = 96 }: { color: string; state: StationState; size?: number }) {
  const { t } = useTranslation();
  return (
    <svg className="nx-robot" width={size} height={size} viewBox="0 0 96 96" role="img" aria-label={t(`bridge.state.${state}`)} data-state={state}>
      <g data-part="glow">
        <ellipse cx="48" cy="90" rx="26" ry="4" fill={color} opacity="0.35" />
      </g>
      <line x1="48" y1="8" x2="48" y2="18" stroke={color} strokeWidth="3" />
      <circle cx="48" cy="7" r="4" fill={color} />
      <rect x="26" y="18" width="44" height="34" rx="9" fill={color} />
      <rect x="32" y="26" width="32" height="14" rx="5" fill="var(--nx-bg)" />
      <g data-part="eyes">
        {state === "done" ? (
          <path d="M37 33 q4 -5 8 0 M51 33 q4 -5 8 0" fill="none" stroke="var(--nx-text)" strokeWidth="2.5" strokeLinecap="round" />
        ) : (
          <>
            <circle cx="40" cy="33" r={state === "idle" ? 2 : 3.5} />
            <circle cx="56" cy="33" r={state === "idle" ? 2 : 3.5} />
          </>
        )}
      </g>
      <rect x="30" y="54" width="36" height="28" rx="7" fill={color} opacity="0.85" />
      <rect x="40" y="62" width="16" height="6" rx="2" fill="var(--nx-bg)" opacity="0.6" />
      <rect data-part="arm" x="16" y="56" width="12" height="7" rx="3.5" fill={color} />
      <rect data-part="arm" x="68" y="56" width="12" height="7" rx="3.5" fill={color} />
      {state === "thinking" ? (
        <g data-part="dots" fill="var(--nx-text)">
          <circle cx="38" cy="14" r="2" />
          <circle cx="48" cy="14" r="2" />
          <circle cx="58" cy="14" r="2" />
        </g>
      ) : null}
      {state === "needs_human" ? (
        <g data-part="alert">
          <circle cx="78" cy="14" r="11" fill="var(--nx-warning)" />
          <text x="78" y="19" textAnchor="middle" fontSize="15" fontWeight="700" fill="var(--nx-bg)">!</text>
        </g>
      ) : null}
      {state === "done" ? (
        <g>
          <circle cx="78" cy="14" r="11" fill="var(--nx-success)" />
          <path d="M72 14 l4 4 l8 -8" fill="none" stroke="var(--nx-bg)" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round" />
        </g>
      ) : null}
    </svg>
  );
}
