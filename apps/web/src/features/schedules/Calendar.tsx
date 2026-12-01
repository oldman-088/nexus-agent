import { ChevronLeft, ChevronRight } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";
import { z } from "zod";
import { Button } from "@/components/ui/Button";
import { cn } from "@/lib/cn";
import { CalendarItemSchema, usePlatform } from "../backend/api/platformQueries";
import { dayKey, monthGrid } from "./calendar";

const SHOWN = 3;
const TONE: Record<string, string> = { planned: "bg-nx-info-bg text-nx-info", completed: "bg-nx-success-bg text-nx-success", failed: "bg-nx-danger-bg text-nx-danger" };

export function Calendar() {
  const { t, i18n } = useTranslation();
  const now = new Date();
  const [month, setMonth] = useState(() => new Date(now.getFullYear(), now.getMonth(), 1));
  const days = monthGrid(month.getFullYear(), month.getMonth(), i18n.language === "en" ? 0 : 6);
  const start = (days[0] as Date).getTime() / 1000;
  const items = usePlatform(`/schedule-calendar?start=${start}&end=${start + days.length * 86400}`, z.object({ items: z.array(CalendarItemSchema) })).data?.items ?? [];
  const byDay = new Map<string, typeof items>();
  for (const item of items) {
    const key = dayKey(new Date(item.at * 1000));
    byDay.set(key, [...(byDay.get(key) ?? []), item]);
  }
  const locale = i18n.language;
  const time = new Intl.DateTimeFormat(locale, { hour: "2-digit", minute: "2-digit" });
  const shift = (n: number): void => setMonth(new Date(month.getFullYear(), month.getMonth() + n, 1));
  return (
    <section aria-label={t("schedules.calendar")} data-testid="calendar">
      <div className="mb-2 flex items-center gap-2">
        <Button size="sm" variant="ghost" aria-label={t("schedules.previous")} onClick={() => shift(-1)}><ChevronLeft className="size-4 nx-flip-rtl" aria-hidden="true" /></Button>
        <h2 className="min-w-40 text-center font-semibold">{new Intl.DateTimeFormat(locale, { month: "long", year: "numeric" }).format(month)}</h2>
        <Button size="sm" variant="ghost" aria-label={t("schedules.next")} onClick={() => shift(1)}><ChevronRight className="size-4 nx-flip-rtl" aria-hidden="true" /></Button>
      </div>
      <div className="grid grid-cols-7 gap-px overflow-hidden rounded-nx-md border border-nx-border bg-nx-border text-xs">
        {days.slice(0, 7).map((d) => <div key={d.getDay()} className="bg-nx-surface-2 p-1 text-center font-medium">{new Intl.DateTimeFormat(locale, { weekday: "short" }).format(d)}</div>)}
        {days.map((d) => {
          const list = byDay.get(dayKey(d)) ?? [];
          return (
            <div key={dayKey(d)} className={cn("min-h-20 bg-nx-surface p-1", d.getMonth() !== month.getMonth() && "bg-nx-surface-2")}>
              <div className={cn("mb-1", dayKey(d) === dayKey(now) ? "font-bold text-nx-accent" : "text-nx-muted")}>{new Intl.DateTimeFormat(locale, { day: "numeric" }).format(d)}</div>
              <ul className="flex flex-col gap-0.5">
                {list.slice(0, SHOWN).map((item, i) => {
                  const text = `${time.format(item.at * 1000)} ${item.name}`;
                  const cls = cn("block truncate rounded-nx-sm px-1", TONE[item.status] ?? "bg-nx-surface-3");
                  return <li key={i} title={`${text} · ${t(`schedules.status.${item.status}`)}`}>{item.run_id ? <Link to={`/runs/${item.run_id}`} className={cls}>{text}</Link> : <span className={cls}>{text}</span>}</li>;
                })}
                {list.length > SHOWN ? <li className="text-nx-muted">{t("schedules.more", { n: list.length - SHOWN })}</li> : null}
              </ul>
            </div>
          );
        })}
      </div>
    </section>
  );
}
