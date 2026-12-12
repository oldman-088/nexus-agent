import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/ui/Button";
import { Card, CardBody, CardHeader } from "@/components/ui/Card";
import { Field, Input, Select } from "@/components/ui/Field";
import { Ltr } from "@/components/ui/Ltr";
import { toast } from "@/components/ui/Toast";
import { useDiagnostics } from "@/features/bridge/api/queries";
import { logout } from "@/features/auth/api";
import { useConnections, useSetApiEnabled } from "@/features/backend/api/queries";
import { useSession } from "@/features/backend/store/session";
import { isLoopbackUrl, useBridgeAuth } from "@/features/bridge/store/bridgeAuth";
import { LANGUAGES } from "@/i18n";
import { formatDuration } from "@/lib/format";
import { ApprovalPolicies } from "./ApprovalPolicies";
import { QualitySettings } from "./QualitySettings";
import { type Language, type Theme, usePreferences } from "@/stores/preferences";

export function SettingsPage() {
  const { t } = useTranslation();
  const prefs = usePreferences();
  const auth = useBridgeAuth();
  const diag = useDiagnostics();
  const [url, setUrl] = useState(auth.url);
  const me = useSession((s) => s.me);
  const canSettings = useSession((s) => s.can("settings:write"));
  const conns = useConnections();
  const setApi = useSetApiEnabled();
  return (
    <div className="mx-auto flex max-w-3xl flex-col gap-6">
      <h1 className="text-2xl font-semibold">{t("settings.title")}</h1>
      <Card aria-labelledby="appearance-title">
        <CardHeader id="appearance-title" title={t("settings.appearance")} />
        <CardBody className="grid gap-4 sm:grid-cols-2">
          <Field label={t("settings.language")}>
            {(id) => (
              <Select id={id} value={prefs.language} onChange={(e) => prefs.setLanguage(e.target.value as Language)}>
                {LANGUAGES.map((l) => (
                  <option key={l.code} value={l.code}>
                    {l.label}
                  </option>
                ))}
              </Select>
            )}
          </Field>
          <Field label={t("settings.theme")}>
            {(id) => (
              <Select id={id} value={prefs.theme} onChange={(e) => prefs.setTheme(e.target.value as Theme)}>
                <option value="dark">{t("settings.themeDark")}</option>
                <option value="light">{t("settings.themeLight")}</option>
              </Select>
            )}
          </Field>
        </CardBody>
      </Card>
      <Card aria-labelledby="account-title">
        <CardHeader id="account-title" title={t("settings.account")} />
        <CardBody className="flex flex-wrap items-center gap-4">
          {me ? (
            <dl className="grid flex-1 grid-cols-2 gap-2 text-sm">
              <dt className="text-nx-muted">{t("auth.email")}</dt>
              <dd><Ltr>{me.user.email}</Ltr></dd>
              <dt className="text-nx-muted">{t("auth.organization")}</dt>
              <dd>{me.organization.name}</dd>
              <dt className="text-nx-muted">{t("settings.role")}</dt>
              <dd>{t(`settings.roles.${me.role}`)}</dd>
            </dl>
          ) : null}
          <Button onClick={() => void logout()}>{t("auth.signOut")}</Button>
        </CardBody>
      </Card>
      <Card aria-labelledby="api-title">
        <CardHeader id="api-title" title={t("settings.apiTitle")} description={t("settings.apiHelp")} />
        <CardBody>
          <label className="flex items-start gap-2 text-sm">
            <input
              type="checkbox"
              className="mt-1"
              checked={conns.data?.api_enabled ?? false}
              disabled={!canSettings || setApi.isPending}
              onChange={(e) => setApi.mutate(e.target.checked, { onSuccess: () => toast("success", t("common.saved")) })}
              data-testid="api-toggle"
            />
            <span>{t("settings.apiToggle")}</span>
          </label>
          {!canSettings ? <p className="mt-2 text-xs text-nx-muted">{t("settings.needAdmin")}</p> : null}
        </CardBody>
      </Card>
      <ApprovalPolicies />
      <QualitySettings />
      <Card aria-labelledby="bridge-title">
        <CardHeader id="bridge-title" title={t("settings.bridge")} description={t("settings.bridgeHelp")} />
        <CardBody className="flex flex-col gap-4">
          <form
            className="flex flex-wrap items-end gap-2"
            onSubmit={(e) => {
              e.preventDefault();
              if (!isLoopbackUrl(url)) {
                toast("danger", t("settings.loopbackOnly"));
                return;
              }
              auth.setUrl(url);
              toast("success", t("common.saved"));
            }}
          >
            <div className="min-w-64 flex-1">
              <Field label={t("settings.bridgeUrl")}>
                {(id) => <Input id={id} dir="ltr" value={url} onChange={(e) => setUrl(e.target.value)} disabled={auth.fromDesktop} />}
              </Field>
            </div>
            <Button type="submit" disabled={auth.fromDesktop}>
              {t("common.save")}
            </Button>
          </form>
          {auth.token && !auth.fromDesktop ? (
            <div>
              <Button variant="ghost" onClick={() => auth.setToken(null)}>
                {t("settings.forgetToken")}
              </Button>
            </div>
          ) : null}
          {diag.data ? (
            <dl className="grid grid-cols-2 gap-2 text-sm">
              <dt className="text-nx-muted">{t("settings.bridgeVersion")}</dt>
              <dd><Ltr>{diag.data.bridge_version}</Ltr></dd>
              <dt className="text-nx-muted">{t("settings.uptime")}</dt>
              <dd>{formatDuration(diag.data.uptime_s * 1000)}</dd>
              <dt className="text-nx-muted">{t("settings.minScript")}</dt>
              <dd><Ltr>{diag.data.min_script_version}</Ltr></dd>
              <dt className="text-nx-muted">{t("settings.allowedOrigins")}</dt>
              <dd className="flex flex-col">{diag.data.allowed_page_origins.map((o) => <Ltr key={o}>{o}</Ltr>)}</dd>
            </dl>
          ) : null}
        </CardBody>
      </Card>
    </div>
  );
}
