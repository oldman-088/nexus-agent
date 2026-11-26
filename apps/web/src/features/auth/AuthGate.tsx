import { useQueryClient } from "@tanstack/react-query";
import { type ReactNode, useEffect } from "react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/ui/Button";
import { ErrorState, LoadingRows } from "@/components/ui/States";
import { useSession } from "../backend/store/session";
import { bootSession } from "./api";
import { AuthForm } from "./AuthForm";

/** Everything behind it needs a signed-in user. Shows setup, login, or a clear "backend not running" state. */
export function AuthGate({ children }: { children: ReactNode }) {
  const { t } = useTranslation();
  const phase = useSession((s) => s.phase);
  const qc = useQueryClient();

  useEffect(() => {
    void bootSession();
  }, []);
  useEffect(() => {
    if (phase === "signed_out" || phase === "needs_setup") qc.clear(); // never keep another user's data around
  }, [phase, qc]);

  if (phase === "loading")
    return (
      <div className="mx-auto mt-[12vh] max-w-md p-4">
        <LoadingRows rows={2} />
      </div>
    );
  if (phase === "backend_down")
    return (
      <div className="mx-auto mt-[12vh] flex max-w-md flex-col gap-3 p-4">
        <ErrorState offline message={t("auth.backendDown")} />
        <div>
          <Button variant="primary" onClick={() => void bootSession()}>
            {t("common.retry")}
          </Button>
        </div>
      </div>
    );
  if (phase === "needs_setup") return <AuthForm mode="setup" />;
  if (phase === "signed_out") return <AuthForm mode="login" />;
  return <>{children}</>;
}
