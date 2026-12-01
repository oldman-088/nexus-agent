import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";
import { Button } from "@/components/ui/Button";
import { Dialog } from "@/components/ui/Dialog";
import { formatNumber } from "@/lib/format";

export const TOUR_STEPS = [
  { key: "connect", to: "/connections" },
  { key: "agent", to: "/agents" },
  { key: "chat", to: "/chat" },
  { key: "team", to: "/teams" },
  { key: "safety", to: "/approvals" },
] as const;

const SEEN = "nexus.tour";

const seen = (): boolean => {
  try {
    return localStorage.getItem(SEEN) === "done";
  } catch {
    return false;
  }
};

/** An invitation on the first visit (never blocking) and a short walk through the product. */
export function Onboarding() {
  const { t } = useTranslation();
  const [dismissed, setDismissed] = useState(seen);
  const [step, setStep] = useState<number | null>(null);
  const finish = (): void => {
    try {
      localStorage.setItem(SEEN, "done");
    } catch {
      /* a private window: the invitation returns next time */
    }
    setStep(null);
    setDismissed(true);
  };
  const current = step === null ? undefined : TOUR_STEPS[step];
  return (
    <>
      <div className="flex flex-wrap items-center gap-3 rounded-nx-lg border border-nx-info bg-nx-info-bg px-4 py-3 text-sm text-nx-info" data-testid="tour-invite" hidden={dismissed}>
        <span className="flex-1">{t("tour.invite")}</span>
        <Button size="sm" variant="primary" onClick={() => setStep(0)} data-testid="tour-start">{t("tour.start")}</Button>
        <Button size="sm" variant="ghost" onClick={finish} data-testid="tour-dismiss">{t("tour.dismiss")}</Button>
      </div>
      {dismissed ? (
        <Button size="sm" variant="ghost" className="self-start" onClick={() => setStep(0)} data-testid="tour-again">{t("tour.again")}</Button>
      ) : null}
      {current && step !== null ? (
        <Dialog open onOpenChange={(o) => (o ? undefined : finish())} title={t(`tour.steps.${current.key}.title`)} description={t("tour.progress", { n: formatNumber(step + 1), total: formatNumber(TOUR_STEPS.length) })}>
          <div className="flex flex-col gap-4 p-5 text-sm" data-testid="tour-step">
            <p>{t(`tour.steps.${current.key}.text`)}</p>
            <div className="flex flex-wrap gap-2">
              <Link to={current.to} onClick={finish} className="inline-flex h-10 items-center rounded-nx-md border border-nx-border bg-nx-surface-2 px-4 hover:bg-nx-surface-3">{t("tour.open")}</Link>
              <span className="flex-1" />
              {step > 0 ? <Button onClick={() => setStep(step - 1)}>{t("common.back")}</Button> : null}
              {step < TOUR_STEPS.length - 1 ? (
                <Button variant="primary" onClick={() => setStep(step + 1)} data-testid="tour-next">{t("common.next")}</Button>
              ) : (
                <Button variant="primary" onClick={finish} data-testid="tour-finish">{t("tour.finish")}</Button>
              )}
            </div>
          </div>
        </Dialog>
      ) : null}
    </>
  );
}
