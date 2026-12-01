import "../connections/adapters/monacoSetup";
import Editor from "@monaco-editor/react";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/ui/Button";
import { usePreferences } from "@/stores/preferences";
import { type Format, fromText, toText } from "./codec";
import type { Definition } from "./model";

/** Two-way view of the definition: canvas edits rewrite the text, valid text edits update the canvas. */
export default function CodeView({ definition, onChange, disabled }: { definition: Definition; onChange(next: Definition, group?: string): void; disabled: boolean }) {
  const { t } = useTranslation();
  const theme = usePreferences((s) => s.theme);
  const [format, setFormat] = useState<Format>("json");
  // While the typed text describes the current definition (or does not parse yet) it is left untouched.
  const [draft, setDraft] = useState<{ text: string; of: Definition } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const text = draft && draft.of === definition ? draft.text : toText(definition, format);
  return (
    <div className="flex size-full flex-col gap-2 p-2">
      <div className="flex items-center gap-2" role="group" aria-label={t("studio.format")}>
        {(["json", "yaml"] as const).map((f) => (
          <Button key={f} size="sm" variant={format === f ? "primary" : "ghost"} aria-pressed={format === f} onClick={() => { setFormat(f); setDraft(null); setError(null); }}>
            {t(`studio.${f}`)}
          </Button>
        ))}
      </div>
      <div dir="ltr" className="min-h-0 flex-1 overflow-hidden rounded-nx-md border border-nx-border" data-testid="code-view">
        <Editor
          height="100%"
          language={format}
          theme={theme === "dark" ? "vs-dark" : "vs"}
          value={text}
          onChange={(value) => {
            const typed = value ?? "";
            if (typed === text) return;
            try {
              const next = fromText(typed);
              setDraft({ text: typed, of: next });
              setError(null);
              onChange(next, "code");
            } catch (e) {
              setDraft({ text: typed, of: definition });
              setError(e instanceof Error ? e.message : String(e));
            }
          }}
          options={{ readOnly: disabled, minimap: { enabled: false }, fontSize: 12, tabSize: 2, scrollBeyondLastLine: false, ariaLabel: t("studio.codeLabel") }}
        />
      </div>
      {error ? <p role="alert" dir="ltr" className="max-h-20 overflow-auto font-mono text-xs text-nx-danger">{error}</p> : null}
    </div>
  );
}
