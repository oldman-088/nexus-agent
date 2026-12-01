import { useState } from "react";
import { useTranslation } from "react-i18next";
import { z } from "zod";
import { Button } from "@/components/ui/Button";
import { Field, Select, Textarea } from "@/components/ui/Field";
import { api } from "../backend/api/client";
import type { McpServer } from "../backend/api/platformQueries";

const Found = z.object({
  resources: z.array(z.object({ uri: z.string() }).passthrough()),
  prompts: z.array(z.object({ name: z.string() }).passthrough()),
});

/** Try a server's tools, resources and prompts directly. */
export function Playground({ server }: { server: McpServer }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const [extra, setExtra] = useState<z.infer<typeof Found>>({ resources: [], prompts: [] });
  const [choice, setChoice] = useState("");
  const [args, setArgs] = useState("{}");
  const [output, setOutput] = useState<{ text: string; bad: boolean } | null>(null);
  const [busy, setBusy] = useState(false);
  const guard = async (work: () => Promise<void>): Promise<void> => {
    setBusy(true);
    try {
      await work();
    } catch (e) {
      setOutput({ text: e instanceof Error ? e.message : String(e), bad: true });
    } finally {
      setBusy(false);
    }
  };
  const show = (): Promise<void> =>
    guard(async () => {
      setOpen(true);
      setExtra(await api(`/mcp/servers/${server.id}/check`, Found, { method: "POST" }));
    });
  const run = (): Promise<void> =>
    guard(async () => {
      const [kind, ...rest] = choice.split("|");
      const name = rest.join("|");
      const base = `/mcp/servers/${server.id}`;
      if (kind === "resource") {
        const r = await api(`${base}/resource`, z.object({ text: z.string() }), { method: "POST", body: { uri: name } });
        setOutput({ text: r.text, bad: false });
        return;
      }
      const body = { name, arguments: JSON.parse(args) as unknown };
      if (kind === "prompt") setOutput({ text: (await api(`${base}/prompt`, z.object({ text: z.string() }), { method: "POST", body })).text, bad: false });
      else {
        const r = await api(`${base}/call`, z.object({ text: z.string(), is_error: z.boolean() }), { method: "POST", body });
        setOutput({ text: r.text, bad: r.is_error });
      }
    });
  if (!open) return <Button size="sm" className="self-start" onClick={() => void show()} data-testid="mcp-playground">{t("mcp.playground")}</Button>;
  return (
    <div className="flex flex-col gap-2 border-t border-nx-border pt-3">
      <h3 className="text-sm font-semibold">{t("mcp.playground")}</h3>
      <Field label={t("mcp.pick")}>
        {(id) => (
          <Select id={id} value={choice} onChange={(e) => { setChoice(e.target.value); setOutput(null); }} data-testid="mcp-choice">
            <option value="">{t("studio.choose")}</option>
            {server.tools.map((x) => <option key={x.name} value={`tool|${x.name}`}>{`${t("mcp.tool")}: ${x.name}`}</option>)}
            {extra.resources.map((x) => <option key={x.uri} value={`resource|${x.uri}`}>{`${t("mcp.resource")}: ${x.uri}`}</option>)}
            {extra.prompts.map((x) => <option key={x.name} value={`prompt|${x.name}`}>{`${t("mcp.prompt")}: ${x.name}`}</option>)}
          </Select>
        )}
      </Field>
      {choice && !choice.startsWith("resource|") ? (
        <Field label={t("mcp.arguments")}>{(id) => <Textarea id={id} dir="ltr" rows={3} className="font-mono text-xs" value={args} onChange={(e) => setArgs(e.target.value)} data-testid="mcp-args" />}</Field>
      ) : null}
      <Button size="sm" variant="primary" className="self-start" disabled={!choice || busy} onClick={() => void run()} data-testid="mcp-run">{t("mcp.run")}</Button>
      {output ? <pre dir="auto" tabIndex={0} aria-label={t("mcp.result")} className={`max-h-60 overflow-auto whitespace-pre-wrap rounded-nx-md bg-nx-surface-2 p-3 font-mono text-xs ${output.bad ? "text-nx-danger" : ""}`} data-testid="mcp-output">{output.text}</pre> : null}
    </div>
  );
}
