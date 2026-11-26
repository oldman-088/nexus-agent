import "./monacoSetup";
import Editor from "@monaco-editor/react";
import { CheckCircle2, FlaskConical, RotateCcw, Save } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/ui/Button";
import { Ltr } from "@/components/ui/Ltr";
import { ErrorState } from "@/components/ui/States";
import { toast } from "@/components/ui/Toast";
import { useResetAdapter, useSaveAdapter, useTabs, useValidateAdapter } from "@/features/bridge/api/queries";
import type { AdapterInfo } from "@/features/bridge/api/schemas";
import { usePreferences } from "@/stores/preferences";
import { SelectorTest } from "../components/SelectorTest";

/** YAML adapter editor (Monaco, loaded lazily). Saving validates on the bridge and pushes to connected tabs. */
export default function AdapterEditor({ adapter, onClose }: { adapter: AdapterInfo; onClose(): void }) {
  const { t } = useTranslation();
  const theme = usePreferences((s) => s.theme);
  const [yaml, setYaml] = useState(adapter.yaml);
  const [errors, setErrors] = useState<Array<{ path: string; message: string }>>([]);
  const validate = useValidateAdapter();
  const save = useSaveAdapter();
  const reset = useResetAdapter();
  const tab = (useTabs().data ?? []).find((x) => x.adapter_id === adapter.id && x.connected);

  const onValidate = (): void =>
    validate.mutate(yaml, {
      onSuccess: (r) => {
        setErrors(r.errors);
        if (r.valid) toast("success", t("adapters.valid"));
      },
    });

  const onSave = (): void =>
    save.mutate(
      { id: adapter.id, yaml },
      {
        onSuccess: (r) => {
          setErrors([]);
          toast("success", t("adapters.saved", { count: r.pushed_to_tabs }));
        },
        onError: (e) => {
          const details = (e as { details?: unknown }).details;
          if (Array.isArray(details)) setErrors(details as Array<{ path: string; message: string }>);
          toast("danger", e.message);
        },
      },
    );

  return (
    <div className="flex flex-col gap-3 p-4">
      <div dir="ltr" className="overflow-hidden rounded-nx-md border border-nx-border" data-testid="adapter-editor">
        <Editor
          height="50vh"
          language="yaml"
          theme={theme === "dark" ? "vs-dark" : "vs"}
          value={yaml}
          onChange={(v) => setYaml(v ?? "")}
          options={{ minimap: { enabled: false }, fontSize: 13, tabSize: 2, scrollBeyondLastLine: false, ariaLabel: t("adapters.editorLabel") }}
        />
      </div>
      {errors.length > 0 ? (
        <ErrorState
          message={
            <ul className="flex flex-col gap-1">
              {errors.map((e, i) => (
                <li key={i}>
                  <Ltr>{e.path || "/"}</Ltr> {e.message}
                </li>
              ))}
            </ul>
          }
        />
      ) : null}
      <div className="flex flex-wrap gap-2">
        <Button onClick={onValidate} disabled={validate.isPending}>
          <CheckCircle2 className="size-4" aria-hidden="true" />
          {t("adapters.validate")}
        </Button>
        <Button variant="primary" onClick={onSave} disabled={save.isPending} data-testid="adapter-save">
          <Save className="size-4" aria-hidden="true" />
          {t("adapters.save")}
        </Button>
        {adapter.overridden ? (
          <Button variant="ghost" onClick={() => reset.mutate(adapter.id, { onSuccess: (r) => setYaml(r.yaml) })}>
            <RotateCcw className="size-4" aria-hidden="true" />
            {t("adapters.reset")}
          </Button>
        ) : null}
        <Button variant="ghost" className="ms-auto" onClick={onClose}>
          {t("common.close")}
        </Button>
      </div>
      <section aria-label={t("adapters.liveTest")} className="rounded-nx-md border border-nx-border p-3">
        <h3 className="mb-2 flex items-center gap-2 text-sm font-semibold">
          <FlaskConical className="size-4" aria-hidden="true" />
          {t("adapters.liveTest")}
        </h3>
        {tab ? <SelectorTest tabId={tab.tab_id} /> : <p className="text-sm text-nx-muted">{t("adapters.noTab")}</p>}
      </section>
    </div>
  );
}
