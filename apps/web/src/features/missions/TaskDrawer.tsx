import { RefreshCw } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Dialog } from "@/components/ui/Dialog";
import { Select } from "@/components/ui/Field";
import { Ltr } from "@/components/ui/Ltr";
import { toast } from "@/components/ui/Toast";
import { ApiError } from "../backend/api/client";
import { useTaskAction } from "../backend/api/teamQueries";
import type { PullRequest, Task, TeamMember } from "../backend/api/teamSchemas";
import { useSession } from "../backend/store/session";
import { TaskActivity } from "./TaskActivity";
import { TaskReviews } from "./TaskReviews";
import { TASK_TONE } from "./statusTone";

export function TaskDrawer({ task, missionId, runId, members, pullRequests, onClose }: { task: Task; missionId: string; runId: string | null; members: TeamMember[]; pullRequests: PullRequest[]; onClose(): void }) {
  const { t } = useTranslation();
  const act = useTaskAction(missionId);
  const canWrite = useSession((s) => s.can("missions:write"));
  const workers = members.filter((m) => m.role !== "manager" && m.role !== "reviewer");
  const [agent, setAgent] = useState(task.assigned_agent_id ?? workers[0]?.agent_id ?? "");
  const run = (action: "retry" | "reassign"): void =>
    act.mutate({ taskId: task.id, action, agentId: agent }, { onSuccess: onClose, onError: (e) => toast("danger", e instanceof ApiError ? t(`missions.errors.${e.code}`, { defaultValue: e.message }) : t("errors.generic")) });
  return (
    <Dialog open onOpenChange={(o) => (o ? undefined : onClose())} title={`${task.key} · ${task.title}`} size="md">
      <div className="flex flex-col gap-4 p-5" data-testid="task-drawer">
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <Badge tone={TASK_TONE[task.status]}>{t(`missions.taskStatus.${task.status}`)}</Badge>
          <Ltr>{task.role}</Ltr>
          <span className="text-nx-muted">{t("missions.attempt", { count: task.attempts })}</span>
          {task.branch ? <Ltr>{task.branch}</Ltr> : null}
        </div>
        {task.description ? <p className="text-sm" dir="auto">{task.description}</p> : null}
        {task.error ? <p role="alert" className="rounded-nx-md border border-nx-danger bg-nx-danger-bg px-3 py-2 text-sm text-nx-danger"><Ltr>{task.error.code}</Ltr> — {task.error.message}</p> : null}
        <TaskActivity runId={runId} taskId={task.id} />
        <TaskReviews runId={runId} taskId={task.id} pullRequests={pullRequests.filter((p) => p.task_id === task.id)} />
        {canWrite && (task.status === "failed" || task.status === "cancelled" || task.status === "pending") ? (
          <div className="flex flex-wrap items-end gap-2">
            {task.status !== "pending" ? <Button variant="primary" onClick={() => run("retry")} disabled={act.isPending} data-testid="retry-task"><RefreshCw className="size-4" aria-hidden="true" />{t("missions.retry")}</Button> : null}
            {workers.length > 0 ? (
              <>
                <Select aria-label={t("missions.reassignTo")} value={agent} onChange={(e) => setAgent(e.target.value)} className="max-w-56">
                  {workers.map((w) => <option key={w.agent_id} value={w.agent_id}>{w.agent_name}</option>)}
                </Select>
                <Button onClick={() => run("reassign")} disabled={act.isPending} data-testid="reassign-task">{t("missions.reassign")}</Button>
              </>
            ) : null}
          </div>
        ) : null}
      </div>
    </Dialog>
  );
}
