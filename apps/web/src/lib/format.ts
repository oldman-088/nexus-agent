import i18n from "@/i18n";

const LOCALES: Record<string, string> = { ar: "ar", en: "en", fa: "fa" };

function locale(): string {
  return LOCALES[i18n.language] ?? "ar";
}

export function formatNumber(value: number): string {
  return new Intl.NumberFormat(locale()).format(value);
}

export function formatDuration(ms: number): string {
  if (ms < 1000) return new Intl.NumberFormat(locale(), { style: "unit", unit: "millisecond" }).format(Math.round(ms));
  return new Intl.NumberFormat(locale(), { style: "unit", unit: "second", maximumFractionDigits: 1 }).format(ms / 1000);
}

/** Relative time from a unix timestamp in seconds ("2 minutes ago", locale-aware). */
export function formatRelative(unixSeconds: number | null | undefined, now = Date.now()): string {
  if (!unixSeconds) return "—";
  const diff = Math.round(unixSeconds - now / 1000);
  const rtf = new Intl.RelativeTimeFormat(locale(), { numeric: "auto" });
  const abs = Math.abs(diff);
  if (abs < 60) return rtf.format(diff, "second");
  if (abs < 3600) return rtf.format(Math.round(diff / 60), "minute");
  if (abs < 86400) return rtf.format(Math.round(diff / 3600), "hour");
  return rtf.format(Math.round(diff / 86400), "day");
}

export function formatDateTime(unixSeconds: number | null | undefined): string {
  if (!unixSeconds) return "—";
  return new Intl.DateTimeFormat(locale(), { dateStyle: "medium", timeStyle: "short" }).format(new Date(unixSeconds * 1000));
}
