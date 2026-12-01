import { useState } from "react";
import { useTranslation } from "react-i18next";
import { useNavigate } from "react-router";
import { Button } from "@/components/ui/Button";
import { Card, CardBody, CardHeader } from "@/components/ui/Card";
import { Field, Input, Select, Textarea } from "@/components/ui/Field";
import { toast } from "@/components/ui/Toast";
import { useConnections, useSaveAgent } from "../../backend/api/queries";
import { ApiError } from "../../backend/api/client";
import type { Agent, AgentSpec } from "../../backend/api/schemas";
import { DEFAULT_AVATAR } from "../avatarColors";
import { PlatformField } from "./PlatformField";
import { RuntimeField } from "./RuntimeField";
import { ToolsField } from "./ToolsField";

export const BLANK_SPEC: AgentSpec = {
  name: "",
  description: "",
  role: "",
  goal: "",
  instructions: "",
  runtime: "native",
  connection_id: null,
  model_settings: { model: null, max_tokens: null },
  tools: [],
  tool_config: {},
  approval_tools: [],
  limits: { max_steps: 8, timeout_s: 300, max_tool_calls: 8 },
  permissions: {},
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
          <Field label={t("agents.goal")}>{(id) => <Input id={id} maxLength={1000} value={spec.goal} onChange={(e) => set("goal", e.target.value)} />}</Field>
          <div className="md:col-span-2">
            <Field label={t("agents.instructions")}>
              {(id) => <Textarea id={id} rows={4} dir="auto" value={spec.instructions} onChange={(e) => set("instructions", e.target.value)} />}
            </Field>
          </div>
        </CardBody>
      </Card>

      <Card>
        <CardHeader title={t("agents.connectionTitle")} description={t("agents.connectionHelp")} />
        <CardBody className="grid gap-4 md:grid-cols-2">
          <Field label={t("agents.connection")}>
            {(id) => (
              <Select id={id} value={spec.connection_id ?? ""} onChange={(e) => set("connection_id", e.target.value || null)} data-testid="agent-connection">
                <option value="">{t("agents.noConnection")}</option>
                {(connections.data?.connections ?? []).filter((c) => c.enabled).map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.name} ({t(`platform.kind.${c.kind}`)})
                  </option>
                ))}
              </Select>
            )}
          </Field>
          {selected && selected.kind !== "browser_session" ? (
            <Field label={t("agents.modelOverride")} hint={t("agents.modelOverrideHint")}>
              {(id, hint) => (
                <Input id={id} dir="ltr" aria-describedby={hint} value={spec.model_settings.model ?? ""} onChange={(e) => set("model_settings", { ...spec.model_settings, model: e.target.value || null })} />
              )}
            </Field>
          ) : null}
          <RuntimeField spec={spec} onChange={setSpec} />
          {selected?.kind === "browser_session" ? <p className="text-sm text-nx-muted md:col-span-2">{t("agents.browserNote")}</p> : null}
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
          <Field label={t("agents.maxSteps")}>{(id) => <Input id={id} type="number" min={1} max={50} value={spec.limits.max_steps} onChange={(e) => limit("max_steps", e.target.value)} />}</Field>
          <Field label={t("agents.maxToolCalls")}>{(id) => <Input id={id} type="number" min={0} max={50} value={spec.limits.max_tool_calls} onChange={(e) => limit("max_tool_calls", e.target.value)} />}</Field>
          <Field label={t("agents.timeout")}>{(id) => <Input id={id} type="number" min={10} max={3600} value={spec.limits.timeout_s} onChange={(e) => limit("timeout_s", e.target.value)} />}</Field>
        </CardBody>
      </Card>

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
