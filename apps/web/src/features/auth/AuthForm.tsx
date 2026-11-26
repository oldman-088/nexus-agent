import { type FormEvent, useState } from "react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/ui/Button";
import { Card, CardBody, CardHeader } from "@/components/ui/Card";
import { Field, Input } from "@/components/ui/Field";
import { ApiError } from "../backend/api/client";
import { login, setupOwner } from "./api";

export const MIN_PASSWORD = 10;

/** First-run owner creation or sign-in. Errors come from the backend as stable codes and are translated here. */
export function AuthForm({ mode }: { mode: "setup" | "login" }) {
  const { t } = useTranslation();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [name, setName] = useState("");
  const [org, setOrg] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const setup = mode === "setup";

  async function submit(e: FormEvent): Promise<void> {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      if (setup) await setupOwner({ email, password, display_name: name, organization_name: org });
      else await login(email, password);
    } catch (err) {
      const code = err instanceof ApiError ? err.code : "generic";
      setError(t(`auth.errors.${code}`, { defaultValue: t("errors.generic") }));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="mx-auto mt-[8vh] w-full max-w-md p-4">
      <Card>
        <CardHeader title={setup ? t("auth.setupTitle") : t("auth.loginTitle")} description={setup ? t("auth.setupHelp") : t("auth.loginHelp")} />
        <CardBody>
          <form onSubmit={(e) => void submit(e)} className="flex flex-col gap-4" data-testid={setup ? "setup-form" : "login-form"}>
            {setup ? (
              <>
                <Field label={t("auth.displayName")}>{(id) => <Input id={id} value={name} onChange={(e) => setName(e.target.value)} autoComplete="name" />}</Field>
                <Field label={t("auth.organization")}>{(id) => <Input id={id} value={org} onChange={(e) => setOrg(e.target.value)} />}</Field>
              </>
            ) : null}
            <Field label={t("auth.email")}>
              {(id) => <Input id={id} dir="ltr" type="email" required value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="username" />}
            </Field>
            <Field label={t("auth.password")} hint={setup ? t("auth.passwordHint", { count: MIN_PASSWORD }) : undefined}>
              {(id, hint) => (
                <Input
                  id={id}
                  dir="ltr"
                  type="password"
                  required
                  minLength={setup ? MIN_PASSWORD : undefined}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  autoComplete={setup ? "new-password" : "current-password"}
                  aria-describedby={hint}
                />
              )}
            </Field>
            {error ? (
              <p role="alert" className="text-sm text-nx-danger" data-testid="auth-error">
                {error}
              </p>
            ) : null}
            <div>
              <Button type="submit" variant="primary" disabled={busy || !email || !password} data-testid="auth-submit">
                {setup ? t("auth.createOwner") : t("auth.signIn")}
              </Button>
            </div>
          </form>
        </CardBody>
      </Card>
    </div>
  );
}
