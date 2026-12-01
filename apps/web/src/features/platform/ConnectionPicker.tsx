import { Bot, Cpu, Globe, Plus } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/ui/Button";
import { Select } from "@/components/ui/Field";
import { cn } from "@/lib/cn";
import { useConnections } from "../backend/api/queries";
import { AddConnectionDialog, type Kind } from "./AddConnectionDialog";
import { CHOICES, type Choice, choiceOf } from "./connectionChoice";

const ICONS = { arena: Globe, local: Cpu, claude: Bot } as const;
const DIALOG_KIND: Record<Choice, Kind> = { arena: "browser_session", local: "local", claude: "claude" };

/**
 * Three ways to connect an agent: an Arena browser profile, a local model, or Claude.
 * Pick one, then pick one of its stored connections or add a new one.
 */
export function ConnectionPicker({ value, onChange }: { value: string | null; onChange(id: string | null): void }) {
  const { t } = useTranslation();
  const conns = useConnections();
  const all = (conns.data?.connections ?? []).filter((c) => c.enabled);
  const current = all.find((c) => c.id === value);
  const [picked, setPicked] = useState<Choice | null>(null);
  const [adding, setAdding] = useState(false);
  const choice: Choice | null = picked ?? (current ? choiceOf(current) : null);
  const options = choice ? all.filter((c) => choiceOf(c) === choice) : [];

  return (
    <div className="flex flex-col gap-3" data-testid="connection-picker">
      <div role="radiogroup" aria-label={t("picker.label")} className="grid gap-2 sm:grid-cols-3">
        {CHOICES.map((c) => {
          const Icon = ICONS[c];
          const count = all.filter((x) => choiceOf(x) === c).length;
          return (
            <button
              key={c}
              type="button"
              role="radio"
              aria-checked={choice === c}
              data-testid={`choice-${c}`}
              onClick={() => {
                setPicked(c);
                const first = all.find((x) => choiceOf(x) === c);
                if (current && choiceOf(current) !== c) onChange(first?.id ?? null);
                else if (!current && first) onChange(first.id);
              }}
              className={cn("flex flex-col gap-1 rounded-nx-md border p-3 text-start", choice === c ? "border-nx-accent bg-nx-surface-2" : "border-nx-border hover:bg-nx-surface-2")}
            >
              <span className="flex items-center gap-2 font-medium">
                <Icon className="size-4" aria-hidden="true" />
                {t(`picker.${c}.title`)}
              </span>
              <span className="text-xs text-nx-muted">{t(`picker.${c}.summary`)}</span>
              <span className="text-xs text-nx-muted">{t("picker.count", { count })}</span>
            </button>
          );
        })}
      </div>

      {choice ? (
        <div className="flex flex-wrap items-center gap-2">
          {options.length > 0 ? (
            <Select aria-label={t("picker.choose")} value={current && choiceOf(current) === choice ? current.id : ""} onChange={(e) => onChange(e.target.value || null)} className="w-auto min-w-56" data-testid="agent-connection">
              <option value="">{t("picker.none")}</option>
              {options.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </Select>
          ) : (
            <p className="text-sm text-nx-muted">{t(`picker.${choice}.empty`)}</p>
          )}
          <Button size="sm" onClick={() => setAdding(true)} data-testid="picker-add">
            <Plus className="size-4" aria-hidden="true" />
            {t("picker.add")}
          </Button>
        </div>
      ) : (
        <p className="text-sm text-nx-muted">{t("picker.hint")}</p>
      )}
      {choice ? <p className="text-xs text-nx-muted">{t(`picker.${choice}.help`)}</p> : null}
      {adding ? (
        <AddConnectionDialog open onOpenChange={setAdding} apiEnabled={conns.data?.api_enabled ?? false} initialKind={choice ? DIALOG_KIND[choice] : undefined} />
      ) : null}
    </div>
  );
}
