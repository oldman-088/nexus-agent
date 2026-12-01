import { ReactFlowProvider } from "@xyflow/react";
import { type KeyboardEvent, lazy, Suspense, useCallback, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useParams } from "react-router";
import { ErrorState, LoadingRows } from "@/components/ui/States";
import { useWorkflow, type WorkflowDetail } from "./api";
import { Canvas } from "./Canvas";
import { ConfigPanel } from "./ConfigPanel";
import { ContextMenu, type MenuItem } from "./ContextMenu";
import { Palette } from "./Palette";
import { TestDrawer } from "./TestDrawer";
import { Toolbar } from "./Toolbar";
import { type Studio, useStudio } from "./useStudio";

const CodeView = lazy(() => import("./CodeView"));

function shortcuts(s: Studio, e: KeyboardEvent): void {
  // typing in a field or the code editor keeps its own shortcuts
  if (e.target instanceof Element && e.target.closest("input, textarea, select, .monaco-editor")) return;
  const key = e.key.toLowerCase();
  const mod = e.ctrlKey || e.metaKey;
  const run: Record<string, () => void> = mod
    ? { z: e.shiftKey ? s.redo : s.undo, y: s.redo, c: () => s.copySelection(), v: s.paste, d: () => s.duplicate(), a: s.selectAll, s: () => void s.save() }
    : { delete: () => s.remove(), backspace: () => s.remove() };
  const action = run[key];
  if (!action) return;
  e.preventDefault();
  action();
}

function Editor({ detail }: { detail: WorkflowDetail }) {
  const { t } = useTranslation();
  const s = useStudio(detail);
  const [codeOpen, setCodeOpen] = useState(false);
  const [menu, setMenu] = useState<{ at: { x: number; y: number }; node: string | null } | null>(null);
  const closeMenu = useCallback(() => setMenu(null), []);
  const only = s.selection.nodes.size === 1 ? [...s.selection.nodes][0] : undefined;
  const target = menu?.node ? (s.selection.nodes.has(menu.node) ? s.selection.nodes : new Set([menu.node])) : null;
  const isStart = menu?.node !== undefined && s.definition.nodes.find((n) => n.id === menu?.node)?.type === "start";
  const items: MenuItem[] = target
    ? [
        { id: "duplicate", label: t("studio.duplicate"), run: () => s.duplicate(target), disabled: !s.canWrite || (isStart && target.size === 1) },
        { id: "copy", label: t("studio.copy"), run: () => s.copySelection(target), disabled: isStart && target.size === 1 },
        { id: "delete", label: t("studio.delete"), run: () => s.remove(target, new Set()), disabled: !s.canWrite || (isStart && target.size === 1) },
      ]
    : [
        { id: "paste", label: t("studio.paste"), run: s.paste, disabled: !s.hasClip || !s.canWrite },
        { id: "select-all", label: t("studio.selectAll"), run: s.selectAll },
        { id: "layout", label: t("studio.autoLayout"), run: s.layout, disabled: !s.canWrite },
      ];
  return (
    <div className="flex flex-col gap-3" onKeyDown={(e) => shortcuts(s, e)}>
      <div>
        <Link to="/workflows" className="text-sm text-nx-accent hover:underline">{t("studio.back")}</Link>
        <h1 className="sr-only">{t("studio.title", { name: s.name })}</h1>
      </div>
      <Toolbar s={s} codeOpen={codeOpen} onToggleCode={() => setCodeOpen((v) => !v)} />
      <div className="grid gap-3 lg:grid-cols-[11rem_minmax(0,1fr)_19rem]">
        <aside className="rounded-nx-lg border border-nx-border bg-nx-surface lg:max-h-[34rem] lg:overflow-auto"><Palette onAdd={(type) => s.add(type)} disabled={!s.canWrite} /></aside>
        <div className="h-[34rem] overflow-hidden rounded-nx-lg border border-nx-border bg-nx-surface">
          {codeOpen ? (
            <Suspense fallback={<LoadingRows />}><CodeView definition={s.definition} onChange={s.set} disabled={!s.canWrite} /></Suspense>
          ) : (
            <ReactFlowProvider>
              <Canvas definition={s.definition} selection={s.selection} onSelection={s.setSelection} onChange={s.set} onDragEnd={s.endGroup} onDropNode={s.add}
                onMenu={(at, node) => setMenu({ at, node })} issues={s.issues} records={s.records} readOnly={!s.canWrite} />
            </ReactFlowProvider>
          )}
        </div>
        <aside className="flex flex-col gap-3 overflow-auto rounded-nx-lg border border-nx-border bg-nx-surface p-3 lg:max-h-[34rem]">
          {only ? (
            <ConfigPanel key={only} definition={s.definition} nodeId={only} onChange={s.set} onBlur={s.endGroup} issues={s.issues} record={s.records[only]} workflowId={detail.workflow.id} disabled={!s.canWrite} />
          ) : (
            <p className="text-sm text-nx-muted">{t("studio.pickNode")}</p>
          )}
          {s.issues.length > 0 ? (
            <section aria-label={t("studio.problemList")}>
              <h2 className="mb-1 text-sm font-semibold">{t("studio.problemList")}</h2>
              <ul className="flex flex-col gap-1" data-testid="issue-list">
                {s.issues.map((i, n) => (
                  <li key={n}>
                    <button type="button" className="w-full rounded-nx-sm bg-nx-danger-bg px-2 py-1 text-start text-xs text-nx-danger"
                      onClick={() => i.node_id && s.setSelection({ nodes: new Set([i.node_id]), edges: new Set() })}>
                      <bdi dir="ltr" className="font-mono">{i.node_id ?? i.edge_id ?? ""}</bdi> <span dir="auto">{i.message}</span>
                    </button>
                  </li>
                ))}
              </ul>
            </section>
          ) : null}
        </aside>
      </div>
      <TestDrawer run={s.run} versions={s.versions} starting={s.busy} hint={String(s.definition.nodes.find((n) => n.type === "start")?.config.input_hint ?? "")} onStart={(input, v) => void s.start(input, v)} />
      {menu ? <ContextMenu at={menu.at} items={items} onClose={closeMenu} label={t("studio.menu")} /> : null}
    </div>
  );
}

/** Studio: the visual editor of one workflow. */
export function StudioPage() {
  const { t } = useTranslation();
  const { id } = useParams();
  const workflow = useWorkflow(id);
  if (workflow.isPending) return <LoadingRows />;
  if (workflow.isError) return <ErrorState message={t("studio.notFound")} onRetry={() => void workflow.refetch()} />;
  return <Editor key={id} detail={workflow.data} />;
}
