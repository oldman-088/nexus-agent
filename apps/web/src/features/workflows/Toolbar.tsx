import { ClipboardPaste, Code2, Copy, CopyPlus, LayoutGrid, Redo2, Save, Trash2, Undo2, UploadCloud } from "lucide-react";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Input, Select } from "@/components/ui/Field";
import { type Format, toText } from "./codec";
import type { Studio } from "./useStudio";

function download(name: string, text: string): void {
  const url = URL.createObjectURL(new Blob([text], { type: "text/plain" }));
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  URL.revokeObjectURL(url);
}

export function Toolbar({ s, codeOpen, onToggleCode }: { s: Studio; codeOpen: boolean; onToggleCode(): void }) {
  const { t } = useTranslation();
  const none = s.selection.nodes.size === 0;
  const icon = (id: string, label: string, child: ReactNode, run: () => void, disabled = false) => (
    <Button size="sm" variant="ghost" aria-label={label} title={label} disabled={disabled} onClick={run} data-testid={`tool-${id}`}>{child}</Button>
  );
  const cls = "size-4";
  return (
    <div role="toolbar" aria-label={t("studio.toolbar")} className="flex flex-wrap items-center gap-1">
      <Input aria-label={t("studio.name")} className="max-w-56" maxLength={120} disabled={!s.canWrite} value={s.name} onChange={(e) => s.setName(e.target.value)} dir="auto" />
      <Badge tone={s.dirty ? "warning" : "success"}><span data-testid="save-state" data-dirty={s.dirty}>{s.dirty ? t("studio.unsaved") : t("studio.allSaved")}</span></Badge>
      {s.issues.length > 0 ? <Badge tone="danger"><span data-testid="issue-count">{t("studio.problems", { count: s.issues.length })}</span></Badge> : null}
      <span className="flex-1" />
      {icon("undo", t("studio.undo"), <Undo2 className={`${cls} nx-flip-rtl`} aria-hidden="true" />, s.undo, !s.canUndo)}
      {icon("redo", t("studio.redo"), <Redo2 className={`${cls} nx-flip-rtl`} aria-hidden="true" />, s.redo, !s.canRedo)}
      {icon("copy", t("studio.copy"), <Copy className={cls} aria-hidden="true" />, () => s.copySelection(), none)}
      {icon("paste", t("studio.paste"), <ClipboardPaste className={cls} aria-hidden="true" />, s.paste, !s.hasClip || !s.canWrite)}
      {icon("duplicate", t("studio.duplicate"), <CopyPlus className={cls} aria-hidden="true" />, () => s.duplicate(), none || !s.canWrite)}
      {icon("delete", t("studio.delete"), <Trash2 className={cls} aria-hidden="true" />, () => s.remove(), (none && s.selection.edges.size === 0) || !s.canWrite)}
      {icon("layout", t("studio.autoLayout"), <LayoutGrid className={cls} aria-hidden="true" />, s.layout, !s.canWrite)}
      <Button size="sm" variant={codeOpen ? "primary" : "ghost"} aria-pressed={codeOpen} onClick={onToggleCode} data-testid="tool-code"><Code2 className={cls} aria-hidden="true" />{t("studio.code")}</Button>
      <div className="w-36">
      <Select aria-label={t("studio.export")} value="" onChange={(e) => e.target.value && download(`${s.name || "workflow"}.${e.target.value}`, toText(s.definition, e.target.value as Format))} data-testid="tool-export">
        <option value="">{t("studio.export")}</option>
        <option value="json">{t("studio.json")}</option>
        <option value="yaml">{t("studio.yaml")}</option>
      </Select>
      </div>
      {s.versions.length > 0 ? (
        <div className="w-44">
        <Select aria-label={t("studio.restore")} value="" disabled={!s.canWrite} onChange={(e) => e.target.value && void s.restore(Number(e.target.value))} data-testid="tool-restore">
          <option value="">{t("studio.restore")}</option>
          {s.versions.map((v) => <option key={v} value={v}>{t("studio.versionN", { n: v })}</option>)}
        </Select>
        </div>
      ) : null}
      <Button size="sm" disabled={!s.dirty || s.busy || !s.canWrite} onClick={() => void s.save()} data-testid="tool-save"><Save className={cls} aria-hidden="true" />{t("studio.saveDraft")}</Button>
      <Button size="sm" variant="primary" disabled={s.busy || !s.canWrite || s.issues.length > 0} onClick={() => void s.publish()} data-testid="tool-publish"><UploadCloud className={cls} aria-hidden="true" />{t("studio.publish")}</Button>
    </div>
  );
}
