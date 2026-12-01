import { CheckCircle2, Circle, GitBranch } from "lucide-react";
import { lazy, Suspense } from "react";
import { useTranslation } from "react-i18next";
import { Link, useParams, useSearchParams } from "react-router";
import { Badge } from "@/components/ui/Badge";
import { Ltr } from "@/components/ui/Ltr";
import { ErrorState, LoadingRows } from "@/components/ui/States";
import { Tabs } from "@/components/ui/Tabs";
import { useSandboxStatus, useWorkspace, type Workspace } from "./api";
import { ArtifactsTab } from "./ArtifactsTab";
import { ChangesTab } from "./ChangesTab";
import { transcript, useLiveOutput } from "./output";

const TerminalView = lazy(() => import("./TerminalView"));
const FilesTab = lazy(() => import("./FilesTab"));

function Terminal({ workspace }: { workspace: Workspace }) {
  const { t } = useTranslation();
  const live = useLiveOutput((s) => s.text[workspace.run_id] ?? "");
  if (workspace.terminal.length === 0 && !live) return <p className="text-sm text-nx-muted">{t("workspace.noCommands")}</p>;
  return (
    <Suspense fallback={<LoadingRows />}>
      <TerminalView text={transcript(workspace.terminal, live)} label={t("workspace.terminalLabel")} />
    </Suspense>
  );
}

function Planner({ workspace }: { workspace: Workspace }) {
  const { t } = useTranslation();
  return (
    <div className="grid gap-4 md:grid-cols-2">
      <section aria-labelledby="todos">
        <h2 id="todos" className="mb-2 text-sm font-semibold">{t("workspace.todos")}</h2>
        {workspace.todos.length === 0 ? <p className="text-sm text-nx-muted">{t("workspace.noTodos")}</p> : (
          <ul className="flex flex-col gap-1" data-testid="todo-list">
            {workspace.todos.map((item, i) => (
              <li key={i} className="flex items-center gap-2 text-sm" data-done={item.done}>
                {item.done ? <CheckCircle2 className="size-4 text-nx-success" aria-label={t("workspace.done")} /> : <Circle className="size-4 text-nx-muted" aria-label={t("workspace.todo")} />}
                <span dir="auto">{item.text}</span>
              </li>
            ))}
          </ul>
        )}
      </section>
      <section aria-labelledby="steps">
        <h2 id="steps" className="mb-2 text-sm font-semibold">{t("workspace.steps")}</h2>
        <ol className="flex flex-col gap-1">
          {workspace.terminal.map((e, i) => (
            <li key={i} className="flex items-center gap-2 text-sm"><Badge tone={e.exit_code === 0 ? "success" : "danger"}>{t("workspace.exit", { code: e.exit_code })}</Badge><Ltr>{`${e.kind}: ${(e.command.split("\n")[0] ?? "").slice(0, 80)}`}</Ltr></li>
          ))}
        </ol>
      </section>
    </div>
  );
}

/** Agent Workspace: what happened inside one run's sandbox. */
export function WorkspacePage() {
  const { t } = useTranslation();
  const { id } = useParams();
  const [params, setParams] = useSearchParams();
  const workspace = useWorkspace(id);
  const sandbox = useSandboxStatus().data;
  if (workspace.isPending) return <LoadingRows />;
  if (workspace.isError) return <ErrorState message={t("errors.generic")} onRetry={() => void workspace.refetch()} />;
  const w = workspace.data;
  const lazily = (node: React.ReactNode) => <Suspense fallback={<LoadingRows />}>{node}</Suspense>;
  return (
    <div className="mx-auto flex max-w-6xl flex-col gap-4">
      <header className="flex flex-wrap items-center gap-3">
        <div className="min-w-0 flex-1">
          <Link to="/workspaces" className="text-sm text-nx-accent hover:underline">{t("workspace.back")}</Link>
          <h1 className="text-xl font-semibold">{t("workspace.one")} <Ltr>{w.run_id}</Ltr></h1>
        </div>
        <Link to={`/runs/${w.run_id}`} className="text-sm text-nx-accent underline">{t("workspace.openRun")}</Link>
      </header>
      <div className="flex flex-wrap items-center gap-3 rounded-nx-md border border-nx-border bg-nx-surface px-3 py-2 text-sm" data-testid="git-bar">
        <GitBranch className="size-4" aria-hidden="true" />
        <span>{t("workspace.branch")}</span>
        <Ltr>{w.git.branch || "—"}</Ltr>
        <Badge tone={w.git.status.length ? "warning" : "success"}>{w.git.status.length ? `${t("workspace.uncommitted")}: ${w.git.status.length}` : t("workspace.clean")}</Badge>
        <span className="ms-auto text-xs text-nx-muted">{t("workspace.noRemote")}</span>
      </div>
      {sandbox ? (
        <p className={sandbox.available ? "text-xs text-nx-muted" : "text-sm text-nx-warning"}>
          {sandbox.available ? t("workspace.limits", { memory: sandbox.limits.memory, disk: sandbox.limits.disk_mb, timeout: sandbox.limits.timeout_s }) : t("workspace.unavailable", { reason: sandbox.reason })}
        </p>
      ) : null}
      <Tabs
        label={t("workspace.tabs")}
        value={params.get("tab") ?? "terminal"}
        onValueChange={(tab) => setParams({ tab }, { replace: true })}
        tabs={[
          { id: "terminal", label: t("workspace.terminal"), content: <Terminal workspace={w} /> },
          { id: "files", label: t("workspace.files"), content: lazily(<FilesTab workspace={w} />) },
          { id: "changes", label: t("workspace.changes"), content: <ChangesTab workspace={w} /> },
          { id: "planner", label: t("workspace.planner"), content: <Planner workspace={w} /> },
          { id: "artifacts", label: t("workspace.artifacts"), content: <ArtifactsTab workspace={w} /> },
        ]}
      />
    </div>
  );
}
