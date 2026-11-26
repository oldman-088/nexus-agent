import { AlertTriangle } from "lucide-react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/ui/Button";

/** Shown instead of a blank page if a screen crashes. Details stay in the console, not on screen. */
export function RouteError() {
  const { t } = useTranslation();
  return (
    <div role="alert" className="mx-auto mt-16 flex max-w-md flex-col items-center gap-3 p-6 text-center">
      <AlertTriangle className="size-8 text-nx-danger" aria-hidden="true" />
      <h1 className="text-lg font-semibold">{t("errors.crashTitle")}</h1>
      <p className="text-sm text-nx-muted">{t("errors.crashBody")}</p>
      <Button variant="primary" onClick={() => window.location.reload()}>
        {t("errors.reload")}
      </Button>
    </div>
  );
}
