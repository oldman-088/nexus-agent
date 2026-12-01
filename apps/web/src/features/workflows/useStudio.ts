import { useCallback, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { useBlocker } from "react-router";
import { useQueryClient } from "@tanstack/react-query";
import { toast } from "@/components/ui/Toast";
import { useSession } from "../backend/store/session";
import { loadVersion, publishWorkflow, saveDraft, startRun, useIssues, useWorkflowRun, type WorkflowDetail } from "./api";
import type { Selection } from "./Canvas";
import { useHistory } from "./history";
import { addNode, autoLayout, type Clip, copy, paste, removeItems } from "./model";

const NOTHING: Selection = { nodes: new Set(), edges: new Set() };

function useDebounced<T>(value: T, ms: number): T {
  const [out, setOut] = useState(value);
  useEffect(() => {
    const id = setTimeout(() => setOut(value), ms);
    return () => clearTimeout(id);
  }, [value, ms]);
  return out;
}

/** State and actions of one open workflow: history, selection, clipboard, saving, publishing and test runs. */
export function useStudio(detail: WorkflowDetail) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const id = detail.workflow.id;
  const history = useHistory(detail.draft);
  const { definition, set } = history;
  const [selection, setSelection] = useState<Selection>(NOTHING);
  const clip = useRef<Clip | null>(null);
  const [hasClip, setHasClip] = useState(false);
  const [name, setName] = useState(detail.workflow.name);
  const [saved, setSaved] = useState({ definition: detail.draft, name: detail.workflow.name, revision: detail.workflow.revision });
  const [versions, setVersions] = useState(detail.versions.map((v) => v.version));
  const [busy, setBusy] = useState(false);
  const [runId, setRunId] = useState<string | null>(null);
  const [ranDefinition, setRanDefinition] = useState<unknown>(null);
  const canWrite = useSession((s) => s.can("workflows:write"));
  const dirty = saved.definition !== definition || saved.name !== name;
  const issues = useIssues(useDebounced(definition, 400), id).data ?? [];
  const run = useWorkflowRun(runId).data;
  const blocker = useBlocker(dirty && canWrite);

  useEffect(() => {
    if (blocker.state !== "blocked") return;
    if (window.confirm(t("studio.leaveUnsaved"))) blocker.proceed();
    else blocker.reset();
  }, [blocker, t]);

  const fail = (e: unknown): void => toast("danger", e instanceof Error ? e.message : t("errors.generic"));

  const save = useCallback(async (): Promise<boolean> => {
    if (!dirty) return true;
    try {
      const w = await saveDraft(id, { name: name.trim() || detail.workflow.name, description: detail.workflow.description, definition, revision: saved.revision });
      setSaved({ definition, name, revision: w.revision });
      void qc.invalidateQueries({ queryKey: ["workflows"] });
      return true;
    } catch (e) {
      toast("danger", e instanceof Error ? e.message : String(e));
      return false;
    }
  }, [dirty, id, name, definition, saved.revision, detail.workflow, qc]);

  const guarded = async (work: () => Promise<void>): Promise<void> => {
    setBusy(true);
    try {
      if (await save()) await work();
    } catch (e) {
      fail(e);
    } finally {
      setBusy(false);
    }
  };

  const remove = (ids = selection.nodes, edges = selection.edges): void => {
    const nodes = new Set([...ids].filter((n) => definition.nodes.find((x) => x.id === n)?.type !== "start"));
    if (!canWrite || nodes.size + edges.size === 0) return;
    set(removeItems(definition, nodes, edges));
    setSelection(NOTHING);
  };
  const copySelection = (ids = selection.nodes): void => {
    const next = copy(definition, ids);
    if (next.nodes.length === 0) return;
    clip.current = next;
    setHasClip(true);
  };
  const insert = (what: Clip | null): void => {
    if (!canWrite || !what) return;
    const out = paste(definition, what);
    set(out.definition);
    setSelection({ nodes: new Set(out.ids), edges: new Set() });
  };

  return {
    ...history,
    selection,
    setSelection,
    name,
    setName,
    dirty,
    busy,
    canWrite,
    issues,
    versions,
    run,
    // node states belong to the graph that ran; after an edit they would be misleading
    records: run && ranDefinition === definition ? run.nodes : {},
    hasClip,
    remove,
    copySelection,
    paste: () => insert(clip.current),
    duplicate: (ids = selection.nodes) => insert(copy(definition, ids)),
    selectAll: () => setSelection({ nodes: new Set(definition.nodes.map((n) => n.id)), edges: new Set() }),
    layout: () => set(autoLayout(definition)),
    add: (type: string, position?: { x: number; y: number }) => {
      const lowest = Math.max(0, ...definition.nodes.map((n) => n.position?.y ?? 0));
      const out = addNode(definition, type, position ?? { x: 0, y: lowest + 110 });
      set(out.definition);
      setSelection({ nodes: new Set([out.id]), edges: new Set() });
    },
    save: () => guarded(async () => toast("success", t("studio.savedToast"))),
    publish: () =>
      guarded(async () => {
        const r = await publishWorkflow(id, "");
        setVersions((v) => [r.version, ...v]);
        void qc.invalidateQueries({ queryKey: ["workflows"] });
        toast("success", t("studio.publishedToast", { n: r.version }));
      }),
    restore: (version: number) => guarded(async () => set(await loadVersion(id, version))),
    start: (input: string, version: number | null) =>
      guarded(async () => {
        const r = await startRun(id, input, version);
        const ran = version === null ? definition : await loadVersion(id, version);
        // highlight the canvas only when it shows the graph that is running
        setRanDefinition(version === null || JSON.stringify(ran) === JSON.stringify(definition) ? definition : null);
        setRunId(r.run_id);
      }),
  };
}
export type Studio = ReturnType<typeof useStudio>;
