import { ChevronDown, Command, Languages, LogOut, Moon, Sun } from "lucide-react";
import { useEffect, useState } from "react";
import { NavLink, Outlet, useLocation } from "react-router";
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
import { NAV_GROUPS, groupOf } from "./navGroups";

const COLLAPSED_KEY = "nx.nav.collapsed";
function loadCollapsed(): string[] {
  try {
    const v: unknown = JSON.parse(localStorage.getItem(COLLAPSED_KEY) ?? "[]");
    return Array.isArray(v) ? v.filter((x): x is string => typeof x === "string") : [];
  } catch {
    return [];
  }
}

export function Layout() {
  const { t } = useTranslation();
  const { language, setLanguage, theme, toggleTheme } = usePreferences();
  const openPalette = usePalette((s) => s.setOpen);
  const pending = useApprovals("pending").data?.length ?? 0;
  const me = useSession((s) => s.me);
  const { pathname } = useLocation();
  const [collapsed, setCollapsed] = useState<string[]>(loadCollapsed);
  const activeGroup = groupOf(pathname);
  const toggleGroup = (id: string): void =>
    setCollapsed((c) => {
      const next = c.includes(id) ? c.filter((x) => x !== id) : [...c, id];
      try {
        localStorage.setItem(COLLAPSED_KEY, JSON.stringify(next));
      } catch {
        /* storage is optional */
      }
      return next;
    });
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
        <nav aria-label={t("nav.main")} className="flex flex-col gap-2">
          {NAV_GROUPS.map((group) => {
            const open = group.id === activeGroup || !collapsed.includes(group.id);
            return (
              <section key={group.id} data-testid={`nav-group-${group.id}`}>
                <button
                  type="button"
                  onClick={() => toggleGroup(group.id)}
                  aria-expanded={open}
                  aria-controls={`nav-${group.id}`}
                  className="flex w-full items-center gap-1 rounded-nx-sm px-3 py-1 text-xs font-semibold uppercase tracking-wide text-nx-muted hover:text-nx-text"
                >
                  <span className="flex-1 text-start">{t(group.key)}</span>
                  <ChevronDown className={cn("size-3 transition-transform", open ? "" : "-rotate-90 rtl:rotate-90")} aria-hidden="true" />
                </button>
                <ul id={`nav-${group.id}`} hidden={!open} className="flex flex-col gap-1">
                  {group.items.map((item) => {
                    const { to, key, icon: Icon } = item;
                    return (
                      <li key={to}>
                        <NavLink
                          to={to}
                          end={item.end === true}
                          className={({ isActive }) =>
                            cn("flex items-center gap-2 rounded-nx-md px-3 py-2 text-sm", isActive ? "bg-nx-surface-3 font-medium" : "text-nx-muted hover:bg-nx-surface-2")
                          }
                        >
                          <Icon className="size-4" aria-hidden="true" />
                          <span className="flex-1">{t(key)}</span>
                          {item.badge && pending > 0 ? (
                            <span className="grid min-w-5 place-items-center rounded-full bg-nx-warning-bg px-1.5 text-xs font-semibold text-nx-warning" data-testid="approvals-badge" aria-label={t("nav.pendingApprovals", { count: pending })}>
                              {pending}
                            </span>
                          ) : null}
                        </NavLink>
                      </li>
                    );
                  })}
                </ul>
              </section>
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
