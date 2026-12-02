import { CheckCircle2, Copy, Download, ExternalLink, Loader2 } from "lucide-react";
import { profileLabel } from "@/features/connections/profileName";
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Field, Input, Select } from "@/components/ui/Field";
import { Ltr } from "@/components/ui/Ltr";
import { ErrorState } from "@/components/ui/States";
import { toast } from "@/components/ui/Toast";
import { bridgeHealth } from "@/features/bridge/api/client";
import { useAdapters, useBrowserProfiles, useCreatePairingCode, useDiagnostics, useLaunchProfile, useTabs } from "@/features/bridge/api/queries";
import { ApiError } from "@/features/backend/api/client";
import { useCreateConnection } from "@/features/backend/api/queries";
import { useBridgeAuth } from "@/features/bridge/store/bridgeAuth";
import { SelectorTest } from "../components/SelectorTest";
import { TabStateBadge } from "../components/TabStateBadge";
import { TermsNotice } from "../components/TermsNotice";
import { TestPrompt } from "../components/TestPrompt";
import { useWizard } from "../store/wizard";

export interface StepProps {
  setReady(ready: boolean): void;
}

function Ok({ children }: { children: React.ReactNode }) {
  return (
    <p className="flex items-center gap-2 text-sm text-nx-success" role="status">
      <CheckCircle2 className="size-4" aria-hidden="true" />
      {children}
    </p>
  );
}

export function TampermonkeyStep({ setReady }: StepProps) {
  const { t } = useTranslation();
  useEffect(() => setReady(true), [setReady]);
  return (
    <div className="flex flex-col gap-3 text-sm">
      <p>{t("wizard.tampermonkey.body")}</p>
      <ul className="list-disc ps-5 text-nx-muted">
        <li>{t("wizard.tampermonkey.chrome")}</li>
        <li>{t("wizard.tampermonkey.firefox")}</li>
      </ul>
      <p>
        <a className="inline-flex items-center gap-1 text-nx-accent underline" href="https://www.tampermonkey.net/" target="_blank" rel="noreferrer noopener">
          <ExternalLink className="size-3.5" aria-hidden="true" />
          <Ltr mono={false}>tampermonkey.net</Ltr>
        </a>
      </p>
    </div>
  );
}

export function UserscriptStep({ setReady }: StepProps) {
  const { t } = useTranslation();
  const url = useBridgeAuth((s) => s.url);
  useEffect(() => setReady(true), [setReady]);
  const scriptUrl = `${url}/userscript/nexus.user.js`;
  return (
    <div className="flex flex-col gap-3 text-sm">
      <p>{t("wizard.userscript.body")}</p>
      <div className="flex flex-wrap items-center gap-2">
        <a className="inline-flex h-10 items-center gap-2 rounded-nx-md bg-nx-accent px-4 font-medium text-nx-on-accent" href={scriptUrl} target="_blank" rel="noreferrer noopener">
          <Download className="size-4" aria-hidden="true" />
          {t("wizard.userscript.install")}
        </a>
        <Ltr>{scriptUrl}</Ltr>
      </div>
      <p className="text-nx-muted">{t("wizard.userscript.permissions")}</p>
    </div>
  );
}

export function BridgeStep({ setReady }: StepProps) {
  const { t } = useTranslation();
  const diag = useDiagnostics();
  const [healthy, setHealthy] = useState<boolean | null>(null);
  useEffect(() => {
    void bridgeHealth().then(setHealthy);
  }, []);
  useEffect(() => setReady(Boolean(diag.data)), [diag.data, setReady]);
  if (healthy === false) return <ErrorState offline message={t("wizard.bridge.offline")} onRetry={() => void bridgeHealth().then(setHealthy)} />;
  if (diag.isError) return <ErrorState message={t("wizard.bridge.badToken")} onRetry={() => void diag.refetch()} />;
  if (!diag.data) return <Loader2 className="size-5 animate-spin" aria-label={t("common.loading")} />;
  return (
    <div className="flex flex-col gap-2 text-sm">
      <Ok>{t("wizard.bridge.ok", { version: diag.data.bridge_version })}</Ok>
      <p className="text-nx-muted">
        {t("wizard.bridge.liveView")}: {diag.data.live_view.reachable ? t("common.yes") : t("common.no")}
      </p>
    </div>
  );
}

export function ProviderStep({ setReady }: StepProps) {
  const { t } = useTranslation();
  const adapters = useAdapters();
  const { adapterId, patch } = useWizard();
  const launch = useLaunchProfile();
  const profiles = useBrowserProfiles();
  const [profileId, setProfileId] = useState("default");
  const adapter = adapters.data?.find((a) => a.id === adapterId);
  useEffect(() => setReady(Boolean(adapter?.usable)), [adapter, setReady]);
  const origin = adapter?.origins[0];
  return (
    <div className="flex flex-col gap-4 text-sm">
      <Field label={t("wizard.provider.choose")}>
        {(id) => (
          <Select id={id} value={adapterId} onChange={(e) => patch({ adapterId: e.target.value })}>
            {(adapters.data ?? []).map((a) => (
              <option key={a.id} value={a.id}>
                {a.name}
              </option>
            ))}
          </Select>
        )}
      </Field>
      {adapter && adapter.terms_required && !adapter.terms_confirmed_at ? <TermsNotice adapter={adapter} /> : null}
      {adapter && !adapter.usable && adapter.origins.length === 0 ? <p className="text-nx-muted">{t("wizard.provider.noOrigins")}</p> : null}
      {adapter?.usable && origin ? (
        <div className="flex flex-col gap-2">
          <p>{t("wizard.provider.openTab")}</p>
          <div className="flex flex-wrap gap-2">
            <a className="inline-flex h-10 items-center gap-2 rounded-nx-md border border-nx-border bg-nx-surface-2 px-4" href={origin} target="_blank" rel="noreferrer noopener">
              <ExternalLink className="size-4" aria-hidden="true" />
              {t("wizard.provider.openNormal")}
            </a>
            {profiles.data && profiles.data.profiles.length > 1 ? (
              <Select aria-label={t("profiles.choose")} value={profileId} onChange={(e) => setProfileId(e.target.value)} className="h-10 w-auto">
                {profiles.data.profiles.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.is_default ? t("profiles.defaultName") : profileLabel(t, p.name)}
                  </option>
                ))}
              </Select>
            ) : null}
            <Button
              onClick={() =>
                launch.mutate(
                  { id: profileId, url: origin },
                  { onSuccess: (r) => toast(r.error ? "danger" : "info", r.error ? t("live.chromeNotFound") : t("live.launched")) },
                )
              }
            >
              {t("live.openManaged")}
            </Button>
          </div>
          <p className="text-xs text-nx-muted">{t("wizard.provider.managedHint")}</p>
        </div>
      ) : null}
    </div>
  );
}

export function PairStep({ setReady }: StepProps) {
  const { t } = useTranslation();
  const create = useCreatePairingCode();
  const tabs = useTabs();
  const adapterId = useWizard((s) => s.adapterId);
  const [now, setNow] = useState(() => Date.now());
  const connected = (tabs.data ?? []).some((x) => x.adapter_id === adapterId && x.connected);
  useEffect(() => setReady(connected), [connected, setReady]);
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(id);
  }, []);
  const code = create.data;
  const left = code ? Math.max(0, Math.round(code.expires_at - now / 1000)) : 0;
  return (
    <div className="flex flex-col gap-3 text-sm">
      <p>{t("wizard.pair.body")}</p>
      {connected ? <Ok>{t("wizard.pair.connected")}</Ok> : null}
      <div className="flex flex-wrap items-center gap-3">
        <Button variant="primary" onClick={() => create.mutate()} disabled={create.isPending}>
          {code ? t("wizard.pair.newCode") : t("wizard.pair.createCode")}
        </Button>
        {code && left > 0 ? (
          <>
            <Ltr className="rounded-nx-md bg-nx-surface-3 px-3 py-2 text-lg tracking-widest" >
              <span data-testid="pairing-code">{code.code}</span>
            </Ltr>
            <Button size="sm" variant="ghost" aria-label={t("common.copy")} onClick={() => void navigator.clipboard?.writeText(code.code)}>
              <Copy className="size-4" aria-hidden="true" />
            </Button>
            <span className="text-nx-muted" aria-live="off">
              {t("wizard.pair.expires", { seconds: left })}
            </span>
          </>
        ) : code ? (
          <Badge tone="warning">{t("wizard.pair.expired")}</Badge>
        ) : null}
      </div>
      <p className="text-xs text-nx-muted">{t("wizard.pair.hint")}</p>
    </div>
  );
}

export function TabStep({ setReady }: StepProps) {
  const { t } = useTranslation();
  const { adapterId, tabId, patch } = useWizard();
  const tabs = (useTabs().data ?? []).filter((x) => x.adapter_id === adapterId && x.connected);
  useEffect(() => {
    if (!tabId && tabs.length === 1 && tabs[0]) patch({ tabId: tabs[0].tab_id });
  }, [tabId, tabs, patch]);
  useEffect(() => setReady(tabs.some((x) => x.tab_id === tabId)), [tabs, tabId, setReady]);
  return (
    <fieldset className="flex flex-col gap-2 text-sm">
      <legend className="mb-2">{t("wizard.tab.body")}</legend>
      {tabs.length === 0 ? <p className="text-nx-muted">{t("wizard.tab.none")}</p> : null}
      {tabs.map((x) => (
        <label key={x.tab_id} className="flex cursor-pointer items-center gap-3 rounded-nx-md border border-nx-border p-3 has-[:checked]:border-nx-accent">
          <input type="radio" name="wizard-tab" checked={tabId === x.tab_id} onChange={() => patch({ tabId: x.tab_id })} />
          <span className="min-w-0 flex-1">
            <span className="block font-medium">{x.page_title || t("tabs.untitled")}</span>
            <Ltr className="text-nx-muted">{x.page_url}</Ltr>
          </span>
          <TabStateBadge state={x.state} />
        </label>
      ))}
    </fieldset>
  );
}

export function SelectorsStep({ setReady }: StepProps) {
  const { t } = useTranslation();
  const tabId = useWizard((s) => s.tabId);
  const patch = useWizard((s) => s.patch);
  const passed = useWizard((s) => s.selectorPassed);
  useEffect(() => setReady(passed), [passed, setReady]);
  if (!tabId) return null;
  return (
    <div className="flex flex-col gap-3 text-sm">
      <p>{t("wizard.selectors.body")}</p>
      <SelectorTest tabId={tabId} onResult={(ok) => patch({ selectorPassed: ok })} />
      {!passed ? <p className="text-xs text-nx-muted">{t("wizard.selectors.failHint")}</p> : null}
    </div>
  );
}

export function PromptStep({ setReady }: StepProps) {
  const { t } = useTranslation();
  const tabId = useWizard((s) => s.tabId);
  const patch = useWizard((s) => s.patch);
  const passed = useWizard((s) => s.promptPassed);
  useEffect(() => setReady(passed), [passed, setReady]);
  if (!tabId) return null;
  return (
    <div className="flex flex-col gap-3 text-sm">
      <p>{t("wizard.prompt.body")}</p>
      <TestPrompt tabId={tabId} onDone={(ok) => patch({ promptPassed: ok })} />
    </div>
  );
}

export function SaveStep({ setReady, onSaved }: StepProps & { onSaved(): void }) {
  const { t } = useTranslation();
  const tabId = useWizard((s) => s.tabId);
  const adapterId = useWizard((s) => s.adapterId);
  const adapters = useAdapters();
  const adapter = adapters.data?.find((a) => a.id === adapterId);
  const [name, setName] = useState(() => t("wizard.save.defaultName", { provider: adapterId }));
  const save = useCreateConnection();
  useEffect(() => setReady(false), [setReady]);
  return (
    <form
      className="flex flex-col gap-3 text-sm"
      onSubmit={(e) => {
        e.preventDefault();
        if (!tabId || !name.trim()) return;
        save.mutate(
          { kind: "browser_session", name: name.trim(), config: { tab_id: tabId }, terms_confirmed: Boolean(adapter?.terms_confirmed_at) },
          {
            onSuccess: () => {
              toast("success", t("wizard.save.done"));
              onSaved();
            },
            onError: (err) => toast("danger", err instanceof ApiError ? t(`platform.errors.${err.code}`, { defaultValue: err.message }) : t("errors.generic")),
          },
        );
      }}
    >
      <p className="text-nx-muted">{t("wizard.save.help")}</p>
      <Field label={t("wizard.save.name")}>{(id) => <Input id={id} value={name} onChange={(e) => setName(e.target.value)} maxLength={80} />}</Field>
      <div>
        <Button type="submit" variant="primary" disabled={!name.trim() || save.isPending} data-testid="wizard-save">
          {t("wizard.save.button")}
        </Button>
      </div>
    </form>
  );
}
