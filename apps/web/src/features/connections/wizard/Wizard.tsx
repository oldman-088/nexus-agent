import { useCallback, useState } from "react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/ui/Button";
import { Dialog } from "@/components/ui/Dialog";
import { cn } from "@/lib/cn";
import { formatNumber } from "@/lib/format";
import { WIZARD_STEPS, useWizard } from "../store/wizard";
import {
  BridgeStep,
  PairStep,
  PromptStep,
  ProviderStep,
  SaveStep,
  SelectorsStep,
  TabStep,
  TampermonkeyStep,
  UserscriptStep,
} from "./steps";

/** "Connect through your browser" in nine steps. Every check runs for real against the bridge. */
export function Wizard() {
  const { t } = useTranslation();
  const { open, step, go, close } = useWizard();
  const [ready, setReadyState] = useState(false);
  const setReady = useCallback((r: boolean) => setReadyState(r), []);
  const key = WIZARD_STEPS[step] ?? "tampermonkey";
  const last = step === WIZARD_STEPS.length - 1;

  const body = (() => {
    switch (key) {
      case "tampermonkey":
        return <TampermonkeyStep setReady={setReady} />;
      case "userscript":
        return <UserscriptStep setReady={setReady} />;
      case "bridge":
        return <BridgeStep setReady={setReady} />;
      case "provider":
        return <ProviderStep setReady={setReady} />;
      case "pair":
        return <PairStep setReady={setReady} />;
      case "tab":
        return <TabStep setReady={setReady} />;
      case "selectors":
        return <SelectorsStep setReady={setReady} />;
      case "prompt":
        return <PromptStep setReady={setReady} />;
      case "save":
        return <SaveStep setReady={setReady} onSaved={close} />;
    }
  })();

  return (
    <Dialog open={open} onOpenChange={(o) => (o ? undefined : close())} title={t("wizard.title")} size="lg">
      <div className="flex flex-col gap-4 p-5" data-testid="wizard" data-step={key}>
        <ol className="flex flex-wrap gap-1" aria-label={t("wizard.progress")}>
          {WIZARD_STEPS.map((s, i) => (
            <li
              key={s}
              aria-current={i === step ? "step" : undefined}
              className={cn("h-1.5 flex-1 rounded-full", i < step ? "bg-nx-success" : i === step ? "bg-nx-accent" : "bg-nx-surface-3")}
            >
              <span className="sr-only">{t(`wizard.${s}.title`)}</span>
            </li>
          ))}
        </ol>
        <div>
          <p className="text-xs text-nx-muted">
            {t("wizard.stepOf", { current: formatNumber(step + 1), total: formatNumber(WIZARD_STEPS.length) })}
          </p>
          <h3 className="text-lg font-semibold">{t(`wizard.${key}.title`)}</h3>
        </div>
        <div key={key}>{body}</div>
        <div className="flex items-center justify-between gap-2 border-t border-nx-border pt-4">
          <Button variant="ghost" onClick={() => go(step - 1)} disabled={step === 0}>
            {t("common.back")}
          </Button>
          {!last ? (
            <Button
              variant="primary"
              onClick={() => {
                setReadyState(false);
                go(step + 1);
              }}
              disabled={!ready}
              data-testid="wizard-next"
            >
              {t("common.next")}
            </Button>
          ) : null}
        </div>
      </div>
    </Dialog>
  );
}
