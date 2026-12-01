export interface Bar {
  key: string;
  label: string;
  value: number;
  text: string; // the value as shown (and read by screen readers)
}

/** Horizontal bars for one measure: one hue, thin marks with rounded data ends, values written next to them. */
export function Bars({ bars, label }: { bars: Bar[]; label: string }) {
  const max = Math.max(1, ...bars.map((b) => b.value));
  return (
    <ul aria-label={label} className="flex flex-col gap-1.5">
      {bars.map((b) => (
        <li key={b.key} title={`${b.label}: ${b.text}`} className="grid grid-cols-[minmax(6rem,12rem)_1fr_auto] items-center gap-3 rounded-nx-sm text-sm hover:bg-nx-surface-2">
          <bdi className="truncate">{b.label}</bdi>
          <span aria-hidden="true" className="h-2.5">
            <span className="block h-full rounded-e bg-nx-accent" style={{ width: `${(b.value / max) * 100}%` }} />
          </span>
          <span className="min-w-12 text-end tabular-nums text-nx-muted">{b.text}</span>
        </li>
      ))}
    </ul>
  );
}
