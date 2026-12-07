import * as RD from "@radix-ui/react-dialog";
import { Command } from "cmdk";
import { useEffect } from "react";
import { useTranslation } from "react-i18next";
import { useNavigate } from "react-router";
import { useTabs } from "@/features/bridge/api/queries";
import { useWizard } from "@/features/connections/store/wizard";
import { useLiveBrowser } from "@/features/live-browser/store/liveStore";
import { LANGUAGES } from "@/i18n";
import { type Language, usePreferences } from "@/stores/preferences";
import { usePalette } from "./store";

interface Item {
  id: string;
  label: string;
  run(): void;
}

/** Ctrl/Cmd+K. Lists only commands that work right now. */
export function CommandPalette() {
  const { t } = useTranslation();
  const { open, setOpen } = usePalette();
  const navigate = useNavigate();
  const startWizard = useWizard((s) => s.start);
  const { toggleTheme, setLanguage } = usePreferences();
  const showLive = useLiveBrowser((s) => s.show);
  const tabs = useTabs().data ?? [];

  useEffect(() => {
    const onKey = (e: KeyboardEvent): void => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setOpen(!usePalette.getState().open);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [setOpen]);

  const items: Item[] = [
    { id: "go-dashboard", label: t("palette.goDashboard"), run: () => void navigate("/dashboard") },
    { id: "go-agents", label: t("palette.goAgents"), run: () => void navigate("/agents") },
    { id: "new-agent", label: t("palette.newAgent"), run: () => void navigate("/agents/new") },
    { id: "go-teams", label: t("palette.goTeams"), run: () => void navigate("/teams") },
    { id: "go-missions", label: t("palette.goMissions"), run: () => void navigate("/missions") },
    { id: "go-bridge", label: t("palette.goBridge"), run: () => void navigate("/bridge") },
    { id: "go-prs", label: t("palette.goPrs"), run: () => void navigate("/pull-requests") },
    { id: "go-orgmap", label: t("palette.goOrgMap"), run: () => void navigate("/org-map") },
    { id: "go-workflows", label: t("palette.goWorkflows"), run: () => void navigate("/workflows") },
    { id: "go-workspaces", label: t("palette.goWorkspaces"), run: () => void navigate("/workspaces") },
    { id: "go-knowledge", label: t("palette.goKnowledge"), run: () => void navigate("/knowledge") },
    { id: "go-memory", label: t("palette.goMemory"), run: () => void navigate("/memory") },
    { id: "go-mcp", label: t("palette.goMcp"), run: () => void navigate("/mcp") },
    { id: "go-schedules", label: t("palette.goSchedules"), run: () => void navigate("/schedules") },
    { id: "go-observability", label: t("palette.goObservability"), run: () => void navigate("/observability") },
    { id: "go-audit", label: t("palette.goAudit"), run: () => void navigate("/audit") },
    { id: "go-chat", label: t("palette.goChat"), run: () => void navigate("/chat") },
    { id: "go-runs", label: t("palette.goRuns"), run: () => void navigate("/runs") },
    { id: "go-approvals", label: t("palette.goApprovals"), run: () => void navigate("/approvals") },
    { id: "go-connections", label: t("palette.goConnections"), run: () => void navigate("/connections") },
    { id: "go-settings", label: t("palette.goSettings"), run: () => void navigate("/settings") },
    {
      id: "wizard",
      label: t("palette.startWizard"),
      run: () => {
        void navigate("/connections");
        startWizard();
      },
    },
    { id: "theme", label: t("palette.toggleTheme"), run: toggleTheme },
    ...LANGUAGES.map((l) => ({ id: `lang-${l.code}`, label: t("palette.language", { language: l.label }), run: () => setLanguage(l.code as Language) })),
    ...tabs
      .filter((tab) => tab.connected)
      .map((tab) => ({
        id: `live-${tab.tab_id}`,
        label: t("palette.liveView", { title: tab.page_title || tab.tab_id }),
        run: () => showLive(tab.tab_id, { needsYou: tab.state === "WAITING_FOR_USER", reason: tab.waiting_reason }),
      })),
  ];

  return (
    <RD.Root open={open} onOpenChange={setOpen}>
      <RD.Portal>
        <RD.Overlay className="fixed inset-0 z-40 bg-nx-overlay" />
        <RD.Content className="fixed inset-x-3 top-[12vh] z-50 mx-auto max-w-xl overflow-hidden rounded-nx-lg border border-nx-border bg-nx-surface shadow-nx-md">
          <RD.Title className="sr-only">{t("palette.title")}</RD.Title>
          <RD.Description className="sr-only">{t("palette.description")}</RD.Description>
          <Command label={t("palette.title")} className="flex flex-col">
            <Command.Input
              autoFocus
              placeholder={t("palette.placeholder")}
              className="h-12 border-b border-nx-border bg-transparent px-4 text-sm outline-none placeholder:text-nx-muted"
            />
            <Command.List className="max-h-80 overflow-auto p-2">
              <Command.Empty className="px-3 py-6 text-center text-sm text-nx-muted">{t("palette.empty")}</Command.Empty>
              {items.map((item) => (
                <Command.Item
                  key={item.id}
                  value={item.label}
                  onSelect={() => {
                    setOpen(false);
                    item.run();
                  }}
                  className="cursor-pointer rounded-nx-md px-3 py-2 text-sm data-[selected=true]:bg-nx-surface-3"
                >
                  {item.label}
                </Command.Item>
              ))}
            </Command.List>
          </Command>
        </RD.Content>
      </RD.Portal>
    </RD.Root>
  );
}
