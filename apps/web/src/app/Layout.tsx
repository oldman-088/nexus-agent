import { Activity, BarChart3, BookOpen, Bot, Brain, CalendarClock, Plug, ScrollText, Cable, CheckCheck, Command, GitPullRequest, LayoutDashboard, Languages, LogOut, MessageSquare, Moon, Network, Rocket, Settings, Sun, SquareTerminal, Users, Waypoints, Workflow } from "lucide-react";
import { useEffect } from "react";
import { NavLink, Outlet } from "react-router";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/ui/Button";
import { Toaster } from "@/components/ui/Toast";
import { CommandPalette } from "@/features/command-palette/CommandPalette";
import { usePalette } from "@/features/command-palette/store";
import { LiveBrowserPanel } from "@/features/live-browser/components/LiveBrowserPanel";
import { LANGUAGES } from "@/i18n";
import { cn } from "@/lib/cn";
import { type Language, usePreferences } from "@/stores/preferences";
import { logout } from "@/features/auth/api";
import { useApprovals } from "@/features/backend/api/queries";
import { useSession } from "@/features/backend/store/session";
import { EmergencyBanner, EmergencyStop } from "@/features/safety/EmergencyStop";
import { NotificationBell } from "@/features/notifications/NotificationBell";
import { autoLoadBridgeToken } from "@/features/bridge/store/bridgeAuth";
import { BridgeStatusChip } from "./BridgeStatusChip";

const NAV = [
  { to: "/", key: "nav.dashboard", icon: LayoutDashboard, end: true },
  { to: "/agents", key: "nav.agents", icon: Bot },
  { to: "/teams", key: "nav.teams", icon: Users },
  { to: "/missions", key: "nav.missions", icon: Rocket },
  { to: "/bridge", key: "nav.bridge", icon: Workflow },
  { to: "/pull-requests", key: "nav.prs", icon: GitPullRequest },
  { to: "/workflows", key: "nav.workflows", icon: Waypoints },
  { to: "/workspaces", key: "nav.workspaces", icon: SquareTerminal },
  { to: "/chat", key: "nav.chat", icon: MessageSquare },
  { to: "/runs", key: "nav.runs", icon: Activity },
  { to: "/approvals", key: "nav.approvals", icon: CheckCheck, badge: true },
  { to: "/knowledge", key: "nav.knowledge", icon: BookOpen },
  { to: "/memory", key: "nav.memory", icon: Brain },
  { to: "/mcp", key: "nav.mcp", icon: Plug },
  { to: "/schedules", key: "nav.schedules", icon: CalendarClock },
  { to: "/observability", key: "nav.observability", icon: BarChart3 },
  { to: "/audit", key: "nav.audit", icon: ScrollText },
  { to: "/connections", key: "nav.connections", icon: Cable },
  { to: "/org-map", key: "nav.orgmap", icon: Network },
  { to: "/settings", key: "nav.settings", icon: Settings },
] as const;

export function Layout() {
  const { t } = useTranslation();
  const { language, setLanguage, theme, toggleTheme } = usePreferences();
  const openPalette = usePalette((s) => s.setOpen);
  const pending = useApprovals("pending").data?.length ?? 0;
  const me = useSession((s) => s.me);
  useEffect(() => {
    void autoLoadBridgeToken();
  }, []);
  return (
    <div className="flex min-h-full flex-col md:flex-row">
      <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:start-2 focus:z-[60] focus:rounded-nx-md focus:bg-nx-accent focus:px-3 focus:py-2 focus:text-nx-on-accent">
        {t("a11y.skipToContent")}
      </a>
      <aside className="flex shrink-0 flex-col gap-1 border-b border-nx-border bg-nx-surface p-3 md:w-60 md:border-b-0 md:border-e">
        <div className="mb-3 flex items-center gap-2 px-2 py-1">
          <span className="grid size-8 place-items-center rounded-nx-md bg-nx-accent text-sm font-bold text-nx-on-accent" aria-hidden="true">
            N
          </span>
          <span className="font-semibold">{t("app.name")}</span>
        </div>
        <nav aria-label={t("nav.main")} className="flex gap-1 md:flex-col">
          {NAV.map((item) => {
            const { to, key, icon: Icon } = item;
            return (
            <NavLink
              key={to}
              to={to}
              end={"end" in item}
              className={({ isActive }) =>
                cn("flex items-center gap-2 rounded-nx-md px-3 py-2 text-sm", isActive ? "bg-nx-surface-3 font-medium" : "text-nx-muted hover:bg-nx-surface-2")
              }
            >
              <Icon className="size-4" aria-hidden="true" />
              <span className="flex-1">{t(key)}</span>
              {"badge" in item && pending > 0 ? (
                <span className="grid min-w-5 place-items-center rounded-full bg-nx-warning-bg px-1.5 text-xs font-semibold text-nx-warning" data-testid="approvals-badge" aria-label={t("nav.pendingApprovals", { count: pending })}>
                  {pending}
                </span>
              ) : null}
            </NavLink>
            );
          })}
        </nav>
      </aside>
      <div className="flex min-w-0 flex-1 flex-col">
        <EmergencyBanner />
        <header className="flex flex-wrap items-center justify-between gap-2 border-b border-nx-border bg-nx-surface px-4 py-2">
          <BridgeStatusChip />
          <div className="flex items-center gap-2">
            <EmergencyStop compact />
            <NotificationBell />
            <Button size="sm" variant="ghost" onClick={() => openPalette(true)} aria-keyshortcuts="Control+K Meta+K">
              <Command className="size-4" aria-hidden="true" />
              <span>{t("palette.open")}</span>
            </Button>
            <label className="flex items-center gap-1 text-sm">
              <Languages className="size-4 text-nx-muted" aria-hidden="true" />
              <span className="sr-only">{t("settings.language")}</span>
              <select
                value={language}
                onChange={(e) => setLanguage(e.target.value as Language)}
                className="h-8 rounded-nx-sm border border-nx-border bg-nx-surface-2 px-2 text-sm"
              >
                {LANGUAGES.map((l) => (
                  <option key={l.code} value={l.code}>
                    {l.label}
                  </option>
                ))}
              </select>
            </label>
            {me ? (
              <Button size="sm" variant="ghost" onClick={() => void logout()} data-testid="sign-out" title={me.user.email}>
                <LogOut className="size-4 nx-flip-rtl" aria-hidden="true" />
                <span>{t("auth.signOut")}</span>
              </Button>
            ) : null}
            <Button size="sm" variant="ghost" onClick={toggleTheme} aria-label={theme === "dark" ? t("settings.themeLight") : t("settings.themeDark")}>
              {theme === "dark" ? <Sun className="size-4" aria-hidden="true" /> : <Moon className="size-4" aria-hidden="true" />}
            </Button>
          </div>
        </header>
        <main id="main" tabIndex={-1} className="min-w-0 flex-1 p-4 md:p-6">
          <Outlet />
        </main>
      </div>
      <CommandPalette />
      <LiveBrowserPanel />
      <Toaster />
    </div>
  );
}
