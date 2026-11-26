import { Plus, RotateCcw, Search, Trash2 } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/ui/Button";
import { Input, Select } from "@/components/ui/Field";
import { EmptyState, LoadingRows } from "@/components/ui/States";
import { cn } from "@/lib/cn";
import { formatRelative } from "@/lib/format";
import { useAgents, useConversationAction, useConversations } from "../../backend/api/queries";

export function ConversationList({ agentId, activeId, onAgent, onOpen, onNew }: { agentId: string | null; activeId: string | null; onAgent(id: string): void; onOpen(id: string): void; onNew(): void }) {
  const { t } = useTranslation();
  const agents = useAgents();
  const [q, setQ] = useState("");
  const [trash, setTrash] = useState(false);
  const list = useConversations(agentId, q, trash);
  const act = useConversationAction();
  return (
    <aside aria-label={t("chat.conversations")} className="flex min-h-0 flex-col gap-3 border-nx-border md:w-72 md:border-e md:pe-3">
      <Select aria-label={t("chat.agent")} value={agentId ?? ""} onChange={(e) => onAgent(e.target.value)} data-testid="chat-agent">
        <option value="" disabled>
          {t("chat.chooseAgent")}
        </option>
        {(agents.data ?? []).filter((a) => a.enabled).map((a) => (
          <option key={a.id} value={a.id}>
            {a.name}
          </option>
        ))}
      </Select>
      <Button variant="primary" onClick={onNew} disabled={!agentId} data-testid="new-chat">
        <Plus className="size-4" aria-hidden="true" />
        {t("chat.newChat")}
      </Button>
      <div className="relative">
        <Search className="pointer-events-none absolute inset-y-0 start-3 my-auto size-4 text-nx-muted" aria-hidden="true" />
        <Input aria-label={t("chat.search")} placeholder={t("chat.search")} value={q} onChange={(e) => setQ(e.target.value)} className="ps-9" />
      </div>
      <label className="flex items-center gap-2 text-xs text-nx-muted">
        <input type="checkbox" checked={trash} onChange={(e) => setTrash(e.target.checked)} />
        {t("chat.showTrash")}
      </label>
      <div className="min-h-0 flex-1 overflow-auto">
        {list.isPending ? (
          <LoadingRows rows={3} />
        ) : (list.data ?? []).length === 0 ? (
          <EmptyState title={trash ? t("chat.trashEmpty") : q ? t("chat.noResults") : t("chat.noConversations")} />
        ) : (
          <ul className="flex flex-col gap-1" data-testid="conversation-list">
            {(list.data ?? []).map((c) => (
              <li key={c.id} className={cn("group flex items-center gap-1 rounded-nx-md", c.id === activeId && "bg-nx-surface-3")}>
                <button type="button" onClick={() => onOpen(c.id)} className="min-w-0 flex-1 px-3 py-2 text-start" aria-current={c.id === activeId ? "true" : undefined}>
                  <span className="block truncate text-sm font-medium" dir="auto">{c.title || t("chat.untitled")}</span>
                  <span className="text-xs text-nx-muted">{formatRelative(c.updated_at)}</span>
                </button>
                <Button size="sm" variant="ghost" aria-label={trash ? t("chat.restore") : t("chat.moveToTrash")} onClick={() => act.mutate({ id: c.id, action: trash ? "restore" : "trash" })}>
                  {trash ? <RotateCcw className="size-3.5" aria-hidden="true" /> : <Trash2 className="size-3.5" aria-hidden="true" />}
                </Button>
              </li>
            ))}
          </ul>
        )}
      </div>
    </aside>
  );
}
