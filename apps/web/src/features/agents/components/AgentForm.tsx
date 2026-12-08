import { useState } from "react";
import { useTranslation } from "react-i18next";
import { useNavigate } from "react-router";
import { Button } from "@/components/ui/Button";
import { Card, CardBody, CardHeader } from "@/components/ui/Card";
import { Field, Input, Select, Textarea } from "@/components/ui/Field";
import { toast } from "@/components/ui/Toast";
import { cn } from "@/lib/cn";
import { choiceOf } from "../../platform/connectionChoice";
import { ConnectionPicker } from "../../platform/ConnectionPicker";
import { ModeToggle } from "../../ui-mode/ModeToggle";
import { useUiMode } from "../../ui-mode/uiMode";
import { useSandboxStatus } from "../../workspace/api";
import { useConnections, useSaveAgent, useTemplateCatalog, useTools } from "../../backend/api/queries";
import { ApiError } from "../../backend/api/client";
import type { Agent, AgentSpec } from "../../backend/api/schemas";
import { DEFAULT_AVATAR } from "../avatarColors";
import { TEMPLATE_IDS, needsSandbox, type TemplateId, applyTemplate } from "../templates";
import { PlatformField } from "./PlatformField";
import { RuntimeField } from "./RuntimeField";
import { ToolsField } from "./ToolsField";

export const BLANK_SPEC: AgentSpec = {
  name: "",
  description: "",
  role: "",
  specialization: "",
  skills: [],
  responsibilities: "",
  goal: "",
  instructions: "",
  runtime: "native",
  connection_id: null,
  fallback_connection_ids: [],
  model_settings: { model: null, max_tokens: null },
  tools: [],
  tool_config: {},
  approval_tools: [],
  limits: { max_steps: 30, timeout_s: 1800, max_tool_calls: 30 },
  permissions: {},
  retry_policy: {},
  avatar_color: DEFAULT_AVATAR,
  middleware: { blocked_terms: [], summarize_after_chars: null },
};

export function AgentForm({ agent }: { agent?: Agent }) {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const connections = useConnections();
  const save = useSaveAgent(agent?.id);
  const [spec, setSpec] = useState<AgentSpec>(agent?.spec ?? BLANK_SPEC);
  const [note, setNote] = useState("");
  const set = <K extends keyof AgentSpec>(k: K, v: AgentSpec[K]): void => setSpec((s) => ({ ...s, [k]: v }));
  const limit = (k: keyof AgentSpec["limits"], v: string): void => setSpec((s) => ({ ...s, limits: { ...s.limits, [k]: Number(v) || 0 } }));
  const selected = connections.data?.connections.find((c) => c.id === spec.connection_id);
  const advanced = useUiMode((m) => m.mode) === "advanced";
  const tools = useTools();
  const catalog = useTemplateCatalog();
  const sandbox = useSandboxStatus().data;
  const [template, setTemplate] = useState<TemplateId | null>(null);

  const otherConnections = (connections.data?.connections ?? []).filter((c) => c.enabled && choiceOf(c) === null);
  const picker = (
    <Field label={t("agents.connection")}>
      {() => (
        <div className="flex flex-col gap-3">
          <ConnectionPicker value={spec.connection_id} onChange={(id) => set("connection_id", id)} />
          {advanced && otherConnections.length > 0 ? (
            <Select aria-label={t("agents.otherConnections")} value={otherConnections.some((c) => c.id === spec.connection_id) ? (spec.connection_id ?? "") : ""} onChange={(e) => e.target.value && set("connection_id", e.target.value)} data-testid="agent-connection-other">
              <option value="">{t("agents.otherConnections")}</option>
              {otherConnections.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name} ({t(`platform.kind.${c.kind}`)})
                </option>
              ))}
            </Select>
          ) : null}
        </div>
      )}
    </Field>
  );

  const pickTemplate = (id: TemplateId): void => {
    setTemplate(id);
    const text = id === "blank" ? { role: "", goal: "", instructions: "" } : { role: t(`templates.${id}.role`), goal: t(`templates.${id}.goal`), instructions: t(`templates.${id}.instructions`) };
    setSpec((s) => applyTemplate(s, catalog.templates[id], text, (tools.data ?? []).map((x) => x.name)));
  };

  const submit = (): void =>
    save.mutate(
      { spec: { ...spec, middleware: { ...spec.middleware, blocked_terms: spec.middleware.blocked_terms.map((x) => x.trim()).filter(Boolean) } }, note },
      {
        onSuccess: (a) => {
          toast("success", t(agent ? "agents.savedVersion" : "agents.created", { version: a.current_version }));
          void navigate(agent ? `/agents/${a.id}` : "/agents");
        },
        onError: (e) => toast("danger", e instanceof ApiError ? t(`agents.errors.${e.code}`, { defaultValue: e.message }) : t("errors.generic")),
      },
    );

  return (
    <form
      className="flex flex-col gap-6"
      onSubmit={(e) => {
        e.preventDefault();
        submit();
      }}
      data-testid="agent-form"
    >
      <ModeToggle />

      {!agent ? (
        <Card>
          <CardHeader title={t("agents.templateTitle")} description={t("agents.templateHelp")} />
          <CardBody>
            <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3" role="group" aria-label={t("agents.templateTitle")}>
              {TEMPLATE_IDS.map((id) => (
                <button
                  key={id}
                  type="button"
                  aria-pressed={template === id}
                  data-testid={`template-${id}`}
                  onClick={() => pickTemplate(id)}
                  className={cn(
                    "flex flex-col gap-1 rounded-nx-md border p-3 text-start",
                    template === id ? "border-nx-accent bg-nx-surface-2" : "border-nx-border hover:bg-nx-surface-2",
                  )}
                >
                  <span className="font-medium">{t(`templates.${id}.name`)}</span>
                  <span className="text-xs text-nx-muted">{t(`templates.${id}.summary`)}</span>
                </button>
              ))}
            </div>
            {template && sandbox && !sandbox.available && needsSandbox(catalog.templates[template]) ? (
              <p role="status" className="text-xs text-nx-warning" data-testid="template-sandbox-note">
                {t("templates.sandboxNote", { reason: sandbox.reason })}
              </p>
            ) : null}
          </CardBody>
        </Card>
      ) : null}

      {!advanced ? (
        <Card>
          <CardHeader title={t("agents.basicsTitle")} description={t("agents.basicsHelp")} />
          <CardBody className="grid gap-4">
            <Field label={t("agents.name")}>{(id) => <Input id={id} required maxLength={120} value={spec.name} onChange={(e) => set("name", e.target.value)} data-testid="agent-name" />}</Field>
            <Field label={t("agents.simpleInstructions")} hint={t("agents.simpleInstructionsHint")}>
              {(id, hint) => <Textarea id={id} rows={5} dir="auto" aria-describedby={hint} value={spec.instructions} onChange={(e) => set("instructions", e.target.value)} />}
            </Field>
            <p className="text-xs text-nx-muted" data-testid="agent-summary">
              {t("agents.summary", { tools: spec.tools.length, steps: spec.limits.max_steps })} {t("agents.summaryAdvanced")}
            </p>
          </CardBody>
        </Card>
      ) : null}

      <Card>
        <CardHeader title={t("agents.connectionTitle")} description={t("agents.connectionHelp")} />
        <CardBody className="grid gap-4 md:grid-cols-2">
          <div className="md:col-span-2">{picker}</div>
          {advanced && selected && selected.kind !== "browser_session" ? (
            <Field label={t("agents.modelOverride")} hint={t("agents.modelOverrideHint")}>
              {(id, hint) => (
                <Input id={id} dir="ltr" aria-describedby={hint} value={spec.model_settings.model ?? ""} onChange={(e) => set("model_settings", { ...spec.model_settings, model: e.target.value || null })} />
              )}
            </Field>
          ) : null}
          {advanced ? (
            <fieldset className="flex flex-col gap-2 md:col-span-2" data-testid="fallbacks">
              <legend className="text-sm font-medium">{t("agents.fallbackTitle")}</legend>
              <p className="text-xs text-nx-muted">{t("agents.fallbackHelp")}</p>
              {(connections.data?.connections ?? [])
                .filter((c) => c.enabled && c.id !== spec.connection_id)
                .map((c) => {
                  const on = spec.fallback_connection_ids.includes(c.id);
                  return (
                    <label key={c.id} className="flex items-center gap-2 text-sm">
                      <input
                        type="checkbox"
                        checked={on}
                        disabled={!on && spec.fallback_connection_ids.length >= 3}
                        onChange={(e) => set("fallback_connection_ids", e.target.checked ? [...spec.fallback_connection_ids, c.id] : spec.fallback_connection_ids.filter((x) => x !== c.id))}
                      />
                      {c.name}
                    </label>
                  );
                })}
            </fieldset>
          ) : null}
          {advanced ? <RuntimeField spec={spec} onChange={setSpec} /> : null}
          {advanced && selected?.kind === "browser_session" ? <p className="text-sm text-nx-muted md:col-span-2">{t("agents.browserNote")}</p> : null}
        </CardBody>
      </Card>

      {advanced ? (
        <>
          <Card>
        <CardHeader title={t("agents.identity")} />
        <CardBody className="grid gap-4 md:grid-cols-2">
          <Field label={t("agents.name")}>{(id) => <Input id={id} required maxLength={120} value={spec.name} onChange={(e) => set("name", e.target.value)} data-testid="agent-name" />}</Field>
          <Field label={t("agents.color")}>
            {(id) => <input id={id} type="color" className="h-10 w-20 cursor-pointer rounded-nx-md border border-nx-border bg-nx-surface-2 p-1" value={spec.avatar_color} onChange={(e) => set("avatar_color", e.target.value)} />}
          </Field>
          <div className="md:col-span-2">
            <Field label={t("agents.description")}>{(id) => <Input id={id} maxLength={2000} value={spec.description} onChange={(e) => set("description", e.target.value)} />}</Field>
          </div>
          <Field label={t("agents.role")}>{(id) => <Input id={id} maxLength={500} value={spec.role} onChange={(e) => set("role", e.target.value)} />}</Field>
          <Field label={t("agents.specialization")} hint={t("agents.specializationHint")}>{(id) => <Input id={id} maxLength={120} value={spec.specialization} onChange={(e) => set("specialization", e.target.value)} data-testid="agent-specialization" />}</Field>
          <Field label={t("agents.skills")} hint={t("agents.skillsHint")}>
            {(id) => <Input id={id} dir="auto" value={spec.skills.join(", ")} onChange={(e) => set("skills", e.target.value.split(/[,،]/).map((x) => x.trim()).filter(Boolean))} data-testid="agent-skills" />}
          </Field>
          <div className="md:col-span-2">
            <Field label={t("agents.responsibilities")}>{(id) => <Textarea id={id} rows={2} dir="auto" maxLength={2000} value={spec.responsibilities} onChange={(e) => set("responsibilities", e.target.value)} />}</Field>
          </div>
          <Field label={t("agents.goal")}>{(id) => <Input id={id} maxLength={1000} value={spec.goal} onChange={(e) => set("goal", e.target.value)} />}</Field>
          <div className="md:col-span-2">
            <Field label={t("agents.instructions")}>
              {(id) => <Textarea id={id} rows={4} dir="auto" value={spec.instructions} onChange={(e) => set("instructions", e.target.value)} />}
            </Field>
          </div>
        </CardBody>
          </Card>

<Card>
        <CardHeader title={t("agents.toolsTitle")} description={t("agents.toolsHelp")} />
        <CardBody>
          <ToolsField spec={spec} onChange={setSpec} />
        </CardBody>
          </Card>

          <Card>
        <CardHeader title={t("agents.platformTitle")} />
        <CardBody>
          <PlatformField spec={spec} onChange={setSpec} />
        </CardBody>
          </Card>

          <Card>
        <CardHeader title={t("agents.limitsTitle")} description={t("agents.limitsHelp")} />
        <CardBody className="grid gap-4 md:grid-cols-3">
          <Field label={t("agents.maxSteps")}>{(id) => <Input id={id} type="number" min={1} max={200} value={spec.limits.max_steps} onChange={(e) => limit("max_steps", e.target.value)} />}</Field>
          <Field label={t("agents.maxToolCalls")}>{(id) => <Input id={id} type="number" min={0} max={200} value={spec.limits.max_tool_calls} onChange={(e) => limit("max_tool_calls", e.target.value)} />}</Field>
          <Field label={t("agents.timeout")}>{(id) => <Input id={id} type="number" min={10} max={14400} value={spec.limits.timeout_s} onChange={(e) => limit("timeout_s", e.target.value)} />}</Field>
        </CardBody>
          </Card>

        </>
      ) : null}

      <div className="flex flex-wrap items-end gap-3">
        {agent ? (
          <div className="min-w-64 flex-1">
            <Field label={t("agents.versionNote")}>{(id) => <Input id={id} maxLength={300} value={note} onChange={(e) => setNote(e.target.value)} />}</Field>
          </div>
        ) : null}
        <Button type="submit" variant="primary" disabled={save.isPending || !spec.name.trim()} data-testid="agent-save">
          {agent ? t("agents.saveNewVersion") : t("agents.create")}
        </Button>
        <Button variant="ghost" onClick={() => void navigate("/agents")}>
          {t("common.cancel")}
        </Button>
      </div>
    </form>
  );
}
