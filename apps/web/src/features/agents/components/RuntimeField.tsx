import { useTranslation } from "react-i18next";
import { z } from "zod";
import { Field, Select } from "@/components/ui/Field";
import { usePlatform } from "../../backend/api/platformQueries";
import type { AgentSpec } from "../../backend/api/schemas";

const Runtimes = z.object({ runtimes: z.array(z.object({ name: z.enum(["native", "autogen"]), installed: z.boolean() })) });

/** Only installed runtimes can be chosen; the choice appears only when there is more than one. */
export function RuntimeField({ spec, onChange }: { spec: AgentSpec; onChange(next: AgentSpec): void }) {
  const { t } = useTranslation();
  const installed = (usePlatform("/system/runtimes", Runtimes).data?.runtimes ?? []).filter((r) => r.installed);
  if (installed.length < 2 && spec.runtime === "native") return null;
  return (
    <Field label={t("agents.runtime")} hint={spec.runtime === "autogen" ? t("agents.autogenHint") : undefined}>
      {(id) => (
        <Select id={id} value={spec.runtime} data-testid="agent-runtime"
          onChange={(e) => {
            const runtime = e.target.value as AgentSpec["runtime"];
            onChange(runtime === "autogen" ? { ...spec, runtime, tools: [], approval_tools: [] } : { ...spec, runtime });
          }}>
          {installed.map((r) => <option key={r.name} value={r.name}>{t(`agents.runtimes.${r.name}`)}</option>)}
        </Select>
      )}
    </Field>
  );
}
