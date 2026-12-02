import { ExternalLink } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/ui/Button";
import { Dialog } from "@/components/ui/Dialog";
import { Field, Input, Select } from "@/components/ui/Field";
import { toast } from "@/components/ui/Toast";
import { applyTemplate, needsSandbox } from "../agents/templates";
import { BLANK_SPEC } from "../agents/components/AgentForm";
import { ApiError } from "../backend/api/client";
import { useConnections, useSaveAgent, useTemplateCatalog, useTools } from "../backend/api/queries";
import { useSaveTeam } from "../backend/api/teamQueries";
import { useCreateProfile, useLaunchProfile } from "../bridge/api/queries";
import { useSandboxStatus } from "../workspace/api";
import { useBridgeAuth } from "../bridge/store/bridgeAuth";
import { MAX_QUICK, MIN_QUICK, clampCount, planQuickTeam } from "./quickTeam";

interface Created {
  name: string;
  profileId: string | null;
  profileName: string | null;
}

const PROFILES = "profiles";

/** One click: a manager, a reviewer and workers, each with its own agent, its own browser profile and a team. */
export function QuickTeamDialog({ onClose }: { onClose(): void }) {
  const { t } = useTranslation();
  const connections = useConnections();
  const tools = useTools();
  const catalog = useTemplateCatalog();
  const sandbox = useSandboxStatus().data;
  const [profileId, setProfileId] = useState("software");
  const hasBridge = Boolean(useBridgeAuth((s) => s.token));
  const createAgent = useSaveAgent();
  const createTeam = useSaveTeam();
  const createProfile = useCreateProfile();
  const launch = useLaunchProfile();
  const [name, setName] = useState("");
  const [count, setCount] = useState("10");
  const [mode, setMode] = useState<string>(hasBridge ? PROFILES : "");
  const [progress, setProgress] = useState<string | null>(null);
  const [created, setCreated] = useState<Created[] | null>(null);
  const [failure, setFailure] = useState<string | null>(null);
  const shared = (connections.data?.connections ?? []).filter((c) => c.enabled);
  const selected = catalog.profiles.find((p) => p.id === profileId) ?? catalog.profiles[0];
  const busy = progress !== null;
  const ready = name.trim().length > 0 && (mode === PROFILES ? hasBridge : mode !== "");

  const run = async (): Promise<void> => {
    const profile = catalog.profiles.find((p) => p.id === profileId) ?? catalog.profiles[0];
    const workerLabel = !profile || profile.id === "software" ? t("quickTeam.role.coder") : t(`templates.${profile.worker}.name`);
    const labels = { manager: t("quickTeam.role.manager"), reviewer: t("quickTeam.role.reviewer"), coder: workerLabel };
    const plan = planQuickTeam(name, Number(count), labels, profile);
    const available = (tools.data ?? []).map((x) => x.name);
    const done: Created[] = [];
    setCreated(done);
    setFailure(null);
    try {
      const members: Array<{ agent_id: string; role: string; capabilities: string[] }> = [];
      for (const [i, m] of plan.entries()) {
        setProgress(t("quickTeam.progress", { current: i + 1, total: plan.length, name: m.name }));
        const profile = mode === PROFILES ? await createProfile.mutateAsync(m.profileName) : null;
        const text = {
          role: t(`templates.${m.template}.role`),
          goal: t(`templates.${m.template}.goal`),
          instructions: t(`templates.${m.template}.instructions`),
        };
        const spec = { ...applyTemplate({ ...BLANK_SPEC, name: m.name }, catalog.templates[m.template], text, available), connection_id: mode === PROFILES ? null : mode };
        const agent = await createAgent.mutateAsync({ spec });
        members.push({ agent_id: agent.id, role: m.role, capabilities: [] });
        done.push({ name: m.name, profileId: profile?.id ?? null, profileName: profile?.name ?? null });
        setCreated([...done]);
      }
      setProgress(t("quickTeam.savingTeam"));
      const limit = plan.length;
      await createTeam.mutateAsync({
        name: name.trim(),
        description: t("quickTeam.description", { count: plan.length }),
        pattern: "hierarchical",
        limits: { max_workers: limit, max_concurrency: limit, max_retries: 2, max_replans: 1, timeout_s: 1800 },
        members,
      });
      toast("success", t("quickTeam.done", { count: plan.length }));
    } catch (e) {
      setFailure(e instanceof ApiError ? e.message : e instanceof Error ? e.message : t("errors.generic"));
    } finally {
      setProgress(null);
    }
  };

  const finished = created !== null && created.length > 0 && failure === null && !busy;

  return (
    <Dialog open onOpenChange={(o) => (o || busy ? undefined : onClose())} title={t("quickTeam.title")} description={t("quickTeam.help")} size="lg">
      <div className="flex flex-col gap-4 p-5" data-testid="quick-team">
        {!finished ? (
          <>
            <div className="grid gap-4 md:grid-cols-2">
              <Field label={t("quickTeam.name")}>{(id) => <Input id={id} maxLength={60} value={name} onChange={(e) => setName(e.target.value)} disabled={busy} data-testid="quick-name" />}</Field>
              <Field label={t("quickTeam.count")} hint={t("quickTeam.countHint", { min: MIN_QUICK, max: MAX_QUICK })}>
                {(id, hint) => <Input id={id} type="number" min={MIN_QUICK} max={MAX_QUICK} aria-describedby={hint} value={count} onChange={(e) => setCount(e.target.value)} onBlur={() => setCount(String(clampCount(Number(count))))} disabled={busy} data-testid="quick-count" />}
              </Field>
            </div>
            <Field label={t("quickTeam.profile")} hint={t("quickTeam.profileHint")}>
              {(id, hint) => (
                <Select id={id} aria-describedby={hint} value={profileId} onChange={(e) => setProfileId(e.target.value)} disabled={busy} data-testid="quick-profile">
                  {catalog.profiles.map((p) => (
                    <option key={p.id} value={p.id}>
                      {t(`quickTeam.profiles.${p.id}`, { defaultValue: p.id })}
                    </option>
                  ))}
                </Select>
              )}
            </Field>
            {sandbox && !sandbox.available && selected && needsSandbox(catalog.templates[selected.worker]) ? (
              <p role="status" className="text-xs text-nx-warning" data-testid="quick-sandbox-note">
                {t("templates.sandboxNote", { reason: sandbox.reason })}
              </p>
            ) : null}
            <Field label={t("quickTeam.connection")} hint={mode === PROFILES ? t("quickTeam.profilesHint") : t("quickTeam.sharedHint")}>
              {(id, hint) => (
                <Select id={id} aria-describedby={hint} value={mode} onChange={(e) => setMode(e.target.value)} disabled={busy} data-testid="quick-mode">
                  {hasBridge ? <option value={PROFILES}>{t("quickTeam.eachProfile")}</option> : <option value="">{t("quickTeam.choose")}</option>}
                  {shared.map((c) => (
                    <option key={c.id} value={c.id}>
                      {t("quickTeam.allUse", { name: c.name })}
                    </option>
                  ))}
                </Select>
              )}
            </Field>
            {progress ? <p role="status" className="text-sm">{progress}</p> : null}
            {failure ? <p role="alert" className="text-sm text-nx-danger">{t("quickTeam.failed", { message: failure })}</p> : null}
            {failure && created && created.length > 0 ? <p className="text-xs text-nx-muted">{t("quickTeam.partial", { count: created.length })}</p> : null}
            <div className="flex gap-2">
              <Button variant="primary" disabled={!ready || busy} onClick={() => void run()} data-testid="quick-create">
                {t("quickTeam.create", { count: clampCount(Number(count)) })}
              </Button>
              <Button variant="ghost" onClick={onClose} disabled={busy}>
                {t("common.cancel")}
              </Button>
            </div>
          </>
        ) : (
          <>
            <p className="text-sm">{t("quickTeam.done", { count: created.length })}</p>
            {mode === PROFILES ? (
              <>
                <p className="text-sm text-nx-muted">{t("quickTeam.nextSteps")}</p>
                <ul className="flex max-h-72 flex-col divide-y divide-nx-border overflow-y-auto" data-testid="quick-result">
                  {created.map((c) => (
                    <li key={c.name} className="flex flex-wrap items-center gap-2 py-2 text-sm">
                      <span className="min-w-0 flex-1 truncate">{c.name}</span>
                      {c.profileId ? (
                        <Button size="sm" onClick={() => launch.mutate({ id: c.profileId as string, url: null }, { onError: (e) => toast("danger", e.message) })}>
                          <ExternalLink className="size-3.5" aria-hidden="true" />
                          {t("profiles.open")}
                        </Button>
                      ) : null}
                    </li>
                  ))}
                </ul>
                <a className="text-sm text-nx-accent underline" href="#/connections">{t("quickTeam.goConnections")}</a>
              </>
            ) : null}
            <div>
              <Button variant="primary" onClick={onClose}>{t("common.close")}</Button>
            </div>
          </>
        )}
      </div>
    </Dialog>
  );
}
