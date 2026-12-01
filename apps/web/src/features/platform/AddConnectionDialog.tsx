import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/ui/Button";
import { Dialog } from "@/components/ui/Dialog";
import { Field, Input, Select } from "@/components/ui/Field";
import { Ltr } from "@/components/ui/Ltr";
import { toast } from "@/components/ui/Toast";
import { useAdapters, useBrowserProfiles } from "../bridge/api/queries";
import { ApiError } from "../backend/api/client";
import { useBackendBridgeTabs, useCreateConnection, useLocalModels, usePullModel, useSetApiEnabled } from "../backend/api/queries";
import { CLAUDE_MODELS } from "./connectionChoice";

export type Kind = "browser_session" | "local" | "api" | "custom" | "claude";
const OLLAMA = "http://127.0.0.1:11434";

function BrowserFields({ name, onDone }: { name: string; onDone(): void }) {
  const { t } = useTranslation();
  const tabs = useBackendBridgeTabs();
  const adapters = useAdapters();
  const create = useCreateConnection();
  const [tabId, setTabId] = useState("");
  const [terms, setTerms] = useState(false);
  const [autoOpen, setAutoOpen] = useState(true);
  const profiles = useBrowserProfiles();
  const list = (tabs.data?.tabs ?? []).filter((x) => x.connected);
  const tab = list.find((x) => x.tab_id === tabId);
  const adapter = adapters.data?.find((a) => a.id === tab?.adapter_id);
  const needsTerms = Boolean(adapter?.real_provider);
  const profile = profiles.data?.profiles.find((p) => p.tab_ids.includes(tabId));
  return (
    <div className="flex flex-col gap-4">
      {tabs.data && !tabs.data.available ? <p className="text-sm text-nx-warning" role="status">{t("platform.bridgeDown")}</p> : null}
      <Field label={t("platform.tab")} hint={list.length === 0 ? t("platform.noTabs") : undefined}>
        {(id, hint) => (
          <Select id={id} aria-describedby={hint} value={tabId} onChange={(e) => setTabId(e.target.value)} data-testid="conn-tab">
            <option value="">{t("platform.chooseTab")}</option>
            {list.map((x) => <option key={x.tab_id} value={x.tab_id}>{x.page_title || x.page_url} ({x.adapter_id})</option>)}
          </Select>
        )}
      </Field>
      {tabId && profile ? (
        <label className="flex items-start gap-2 text-sm" data-testid="profile-auto">
          <input type="checkbox" className="mt-1" checked={autoOpen} onChange={(e) => setAutoOpen(e.target.checked)} />
          <span>{t("platform.profileAuto", { name: profile.is_default ? t("profiles.defaultName") : profile.name })}</span>
        </label>
      ) : null}
      {needsTerms ? (
        <label className="flex items-start gap-2 text-sm">
          <input type="checkbox" className="mt-1" checked={terms} onChange={(e) => setTerms(e.target.checked)} />
          <span>{t("terms.checkbox", { name: adapter?.name ?? "" })}</span>
        </label>
      ) : null}
      <div>
        <Button variant="primary" disabled={!tabId || !name.trim() || create.isPending || (needsTerms && !terms)} data-testid="conn-create"
          onClick={() => create.mutate({ kind: "browser_session", name, config: { tab_id: tabId, ...(profile && autoOpen ? { profile_id: profile.id } : {}) }, terms_confirmed: terms }, { onSuccess: () => { toast("success", t("platform.created")); onDone(); }, onError: (e) => toast("danger", e instanceof ApiError ? t(`platform.errors.${e.code}`, { defaultValue: e.message }) : t("errors.generic")) })}>
          {t("platform.create")}
        </Button>
      </div>
    </div>
  );
}

function LocalFields({ name, onDone }: { name: string; onDone(): void }) {
  const { t } = useTranslation();
  const [url, setUrl] = useState(OLLAMA);
  const [model, setModel] = useState("");
  const [tools, setTools] = useState(false);
  const [pull, setPull] = useState("");
  const models = useLocalModels(url);
  const create = useCreateConnection();
  const pullModel = usePullModel();
  return (
    <div className="flex flex-col gap-4">
      <Field label={t("platform.ollamaUrl")}>{(id) => <Input id={id} dir="ltr" value={url} onChange={(e) => setUrl(e.target.value)} />}</Field>
      {models.data && !models.data.available ? <p className="text-sm text-nx-warning" role="status">{t("platform.ollamaDown")}</p> : null}
      <Field label={t("platform.model")} hint={models.data?.available && models.data.models.length === 0 ? t("platform.noModels") : undefined}>
        {(id, hint) => (
          <>
            <Input id={id} dir="ltr" list="ollama-models" aria-describedby={hint} value={model} onChange={(e) => setModel(e.target.value)} data-testid="conn-model" />
            <datalist id="ollama-models">{(models.data?.models ?? []).map((m) => <option key={m} value={m} />)}</datalist>
          </>
        )}
      </Field>
      <label className="flex items-start gap-2 text-sm"><input type="checkbox" className="mt-1" checked={tools} onChange={(e) => setTools(e.target.checked)} /><span>{t("platform.nativeTools")}</span></label>
      <div className="flex flex-wrap items-end gap-2 rounded-nx-md border border-nx-border p-3">
        <div className="min-w-48 flex-1"><Field label={t("platform.pullLabel")}>{(id) => <Input id={id} dir="ltr" placeholder="llama3.2" value={pull} onChange={(e) => setPull(e.target.value)} />}</Field></div>
        <Button disabled={!pull.trim() || pullModel.isPending} onClick={() => pullModel.mutate({ name: pull.trim(), base_url: url }, { onSuccess: () => toast("info", t("platform.pullStarted")) })}>{t("platform.pull")}</Button>
      </div>
      <div><Button variant="primary" disabled={!model.trim() || !name.trim() || create.isPending} onClick={() => create.mutate({ kind: "local", name, config: { base_url: url, model: model.trim(), native_tools: tools } }, { onSuccess: () => { toast("success", t("platform.created")); onDone(); }, onError: (e) => toast("danger", e instanceof ApiError ? t(`platform.errors.${e.code}`, { defaultValue: e.message }) : t("errors.generic")) })}>{t("platform.create")}</Button></div>
    </div>
  );
}

function ApiFields({ name, onDone }: { name: string; onDone(): void }) {
  const { t } = useTranslation();
  const [url, setUrl] = useState("");
  const [model, setModel] = useState("");
  const [key, setKey] = useState("");
  const [tools, setTools] = useState(false);
  const create = useCreateConnection();
  return (
    <div className="flex flex-col gap-4">
      <Field label={t("platform.endpoint")} hint={<Ltr>https://api.example.com/v1</Ltr>}>{(id) => <Input id={id} dir="ltr" value={url} onChange={(e) => setUrl(e.target.value)} />}</Field>
      <Field label={t("platform.model")}>{(id) => <Input id={id} dir="ltr" value={model} onChange={(e) => setModel(e.target.value)} />}</Field>
      <Field label={t("platform.apiKey")} hint={t("platform.apiKeyHint")}>{(id, hint) => <Input id={id} dir="ltr" type="password" autoComplete="off" aria-describedby={hint} value={key} onChange={(e) => setKey(e.target.value)} />}</Field>
      <label className="flex items-start gap-2 text-sm"><input type="checkbox" className="mt-1" checked={tools} onChange={(e) => setTools(e.target.checked)} /><span>{t("platform.nativeTools")}</span></label>
      <div><Button variant="primary" disabled={!url || !model || !key || !name.trim() || create.isPending} onClick={() => create.mutate({ kind: "api", name, api_key: key, config: { base_url: url, model, native_tools: tools } }, { onSuccess: () => { toast("success", t("platform.created")); onDone(); }, onError: (e) => toast("danger", e instanceof ApiError ? t(`platform.errors.${e.code}`, { defaultValue: e.message }) : t("errors.generic")) })}>{t("platform.create")}</Button></div>
    </div>
  );
}

function ClaudeFields({ name, apiEnabled, onDone }: { name: string; apiEnabled: boolean; onDone(): void }) {
  const { t } = useTranslation();
  const [model, setModel] = useState<string>(CLAUDE_MODELS[0]);
  const [key, setKey] = useState("");
  const create = useCreateConnection();
  const enable = useSetApiEnabled();
  const fail = (e: unknown): void => toast("danger", e instanceof ApiError ? t(`platform.errors.${e.code}`, { defaultValue: e.message }) : t("errors.generic"));
  return (
    <div className="flex flex-col gap-4">
      <p className="text-sm text-nx-muted">{t("platform.claudeNote")}</p>
      {!apiEnabled ? (
        <div className="flex flex-wrap items-center gap-3 rounded-nx-md border border-nx-border p-3">
          <p className="min-w-48 flex-1 text-sm text-nx-warning">{t("platform.claudeNeedsApi")}</p>
          <Button onClick={() => enable.mutate(true, { onError: fail })} disabled={enable.isPending} data-testid="enable-api">
            {t("platform.enableApi")}
          </Button>
        </div>
      ) : null}
      <Field label={t("platform.model")} hint={t("platform.claudeModelHint")}>
        {(id, hint) => (
          <>
            <Input id={id} dir="ltr" list="claude-models" aria-describedby={hint} value={model} onChange={(e) => setModel(e.target.value)} data-testid="claude-model" />
            <datalist id="claude-models">{CLAUDE_MODELS.map((m) => <option key={m} value={m} />)}</datalist>
          </>
        )}
      </Field>
      <Field label={t("platform.apiKey")} hint={t("platform.claudeKeyHint")}>
        {(id, hint) => <Input id={id} dir="ltr" type="password" autoComplete="off" aria-describedby={hint} value={key} onChange={(e) => setKey(e.target.value)} data-testid="claude-key" />}
      </Field>
      <div>
        <Button variant="primary" disabled={!apiEnabled || !model.trim() || !key || !name.trim() || create.isPending} data-testid="claude-create"
          onClick={() => create.mutate({ kind: "api", name, api_key: key, config: { provider: "anthropic", model: model.trim() } }, { onSuccess: () => { toast("success", t("platform.created")); onDone(); }, onError: fail })}>
          {t("platform.create")}
        </Button>
      </div>
    </div>
  );
}

function DemoFields({ name, onDone }: { name: string; onDone(): void }) {
  const { t } = useTranslation();
  const [delay, setDelay] = useState("60");
  const create = useCreateConnection();
  return (
    <div className="flex flex-col gap-4">
      <p className="text-sm text-nx-muted">{t("platform.demoNote")}</p>
      <Field label={t("platform.demoDelay")}>{(id) => <Input id={id} type="number" min={0} max={2000} dir="ltr" value={delay} onChange={(e) => setDelay(e.target.value)} />}</Field>
      <div>
        <Button variant="primary" disabled={!name.trim() || create.isPending} data-testid="conn-create"
          onClick={() => create.mutate({ kind: "custom", name, config: { engine: "demo", delay_ms: Number(delay) || 0 } }, { onSuccess: () => { toast("success", t("platform.created")); onDone(); }, onError: (e) => toast("danger", e instanceof ApiError ? t(`platform.errors.${e.code}`, { defaultValue: e.message }) : t("errors.generic")) })}>
          {t("platform.create")}
        </Button>
      </div>
    </div>
  );
}

export function AddConnectionDialog({ open, onOpenChange, apiEnabled, initialKind }: { open: boolean; onOpenChange(o: boolean): void; apiEnabled: boolean; initialKind?: Kind }) {
  const { t } = useTranslation();
  const [kind, setKind] = useState<Kind>(initialKind ?? "browser_session");
  const [name, setName] = useState("");
  const done = (): void => { setName(""); onOpenChange(false); };
  return (
    <Dialog open={open} onOpenChange={onOpenChange} title={t("platform.addTitle")} description={t("platform.addHelp")} size="lg">
      <div className="flex flex-col gap-4 p-5" data-testid="add-connection-dialog">
        <Field label={t("platform.kindLabel")}>
          {(id) => (
            <Select id={id} value={kind} onChange={(e) => setKind(e.target.value as Kind)} data-testid="conn-kind">
              <option value="browser_session">{t("platform.kind.browser_session")}</option>
              <option value="local">{t("platform.kind.local")}</option>
              <option value="claude">{t("platform.kind.claude")}</option>
              <option value="custom">{t("platform.kind.custom")}</option>
              {apiEnabled ? <option value="api">{t("platform.kind.api")}</option> : null}
            </Select>
          )}
        </Field>
        <Field label={t("platform.name")}>{(id) => <Input id={id} maxLength={120} value={name} onChange={(e) => setName(e.target.value)} data-testid="conn-name" />}</Field>
        {kind === "browser_session" ? <BrowserFields name={name} onDone={done} /> : kind === "local" ? <LocalFields name={name} onDone={done} /> : kind === "custom" ? <DemoFields name={name} onDone={done} /> : kind === "claude" ? <ClaudeFields name={name} apiEnabled={apiEnabled} onDone={done} /> : <ApiFields name={name} onDone={done} />}
      </div>
    </Dialog>
  );
}
