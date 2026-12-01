import "../connections/adapters/monacoSetup";
import "monaco-editor/languages/definitions/python/register";
import "monaco-editor/languages/definitions/markdown/register";
import Editor from "@monaco-editor/react";
import { File } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Ltr } from "@/components/ui/Ltr";
import { LoadingRows } from "@/components/ui/States";
import { cn } from "@/lib/cn";
import { formatNumber } from "@/lib/format";
import { usePreferences } from "@/stores/preferences";
import { useFile, type Workspace } from "./api";

const LANGUAGES: Record<string, string> = { py: "python", md: "markdown", yaml: "yaml", yml: "yaml" };

/** The file tree of the workspace and a read-only viewer. */
export default function FilesTab({ workspace }: { workspace: Workspace }) {
  const { t } = useTranslation();
  const theme = usePreferences((s) => s.theme);
  const [chosen, setChosen] = useState<string | null>(null);
  const file = useFile(workspace.run_id, chosen, workspace.updated_at);
  if (workspace.files.length === 0) return <p className="text-sm text-nx-muted">{t("workspace.noFiles")}</p>;
  return (
    <div className="grid gap-3 md:grid-cols-[16rem_minmax(0,1fr)]">
      <ul aria-label={t("workspace.fileList")} className="flex max-h-[28rem] flex-col overflow-auto" data-testid="file-tree">
        {workspace.files.map((f) => {
          const depth = f.path.split("/").length - 1;
          return (
            <li key={f.path}>
              <button type="button" aria-pressed={chosen === f.path} onClick={() => setChosen(f.path)}
                className={cn("flex w-full items-center gap-2 rounded-nx-sm px-2 py-1 text-start text-sm hover:bg-nx-surface-2", chosen === f.path && "bg-nx-surface-3")}
                style={{ paddingInlineStart: `${0.5 + depth}rem` }}>
                <File className="size-3.5 shrink-0" aria-hidden="true" />
                <Ltr>{f.path}</Ltr>
                <span className="ms-auto text-xs text-nx-muted">{formatNumber(f.size)}</span>
              </button>
            </li>
          );
        })}
      </ul>
      <section aria-label={t("workspace.fileContent")} className="min-w-0">
        {!chosen ? (
          <p className="text-sm text-nx-muted">{t("workspace.pickFile")}</p>
        ) : !file.data ? (
          <LoadingRows />
        ) : file.data.binary ? (
          <p className="text-sm text-nx-muted">{t("workspace.binary")}</p>
        ) : (
          <>
            {file.data.truncated ? <p className="text-xs text-nx-warning">{t("workspace.truncated")}</p> : null}
            <div dir="ltr" className="overflow-hidden rounded-nx-md border border-nx-border" data-testid="file-viewer">
              <Editor height="28rem" path={chosen} language={LANGUAGES[chosen.split(".").pop() ?? ""] ?? "plaintext"} theme={theme === "dark" ? "vs-dark" : "vs"} value={file.data.content}
                options={{ readOnly: true, domReadOnly: true, minimap: { enabled: false }, fontSize: 13, scrollBeyondLastLine: false, ariaLabel: t("workspace.fileContent") }} />
            </div>
          </>
        )}
      </section>
    </div>
  );
}
