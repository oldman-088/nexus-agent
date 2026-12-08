import { Activity, BarChart3, BookOpen, Bot, Brain, CalendarClock, Cable, CheckCheck, GitPullRequest, LayoutDashboard, type LucideIcon, MessageSquare, Network, Plug, Rocket, ScrollText, Settings, ShieldAlert, SquareTerminal, Users, Waypoints, Workflow } from "lucide-react";

export interface NavItem {
  to: string;
  key: string;
  icon: LucideIcon;
  end?: boolean;
  badge?: boolean;
}
export interface NavGroup {
  id: string;
  key: string;
  items: NavItem[];
}

/** The sidebar, grouped. Every route that existed before is still here with the same path. */
export const NAV_GROUPS: NavGroup[] = [
  {
    id: "command",
    key: "nav.group.command",
    items: [
      { to: "/", key: "nav.chat", icon: MessageSquare, end: true },
      { to: "/dashboard", key: "nav.dashboard", icon: LayoutDashboard },
      { to: "/bridge", key: "nav.bridge", icon: Workflow },
    ],
  },
  {
    id: "organization",
    key: "nav.group.organization",
    items: [
      { to: "/agents", key: "nav.agents", icon: Bot },
      { to: "/teams", key: "nav.teams", icon: Users },
      { to: "/org-map", key: "nav.orgmap", icon: Network },
    ],
  },
  {
    id: "work",
    key: "nav.group.work",
    items: [
      { to: "/missions", key: "nav.missions", icon: Rocket },
      { to: "/pull-requests", key: "nav.prs", icon: GitPullRequest },
      { to: "/workflows", key: "nav.workflows", icon: Waypoints },
      { to: "/workspaces", key: "nav.workspaces", icon: SquareTerminal },
      { to: "/schedules", key: "nav.schedules", icon: CalendarClock },
      { to: "/approvals", key: "nav.approvals", icon: CheckCheck, badge: true },
    ],
  },
  {
    id: "monitoring",
    key: "nav.group.monitoring",
    items: [
      { to: "/runs", key: "nav.runs", icon: Activity },
      { to: "/observability", key: "nav.observability", icon: BarChart3 },
      { to: "/audit", key: "nav.audit", icon: ScrollText },
    ],
  },
  {
    id: "connections",
    key: "nav.group.connections",
    items: [
      { to: "/connections", key: "nav.connections", icon: Cable },
      { to: "/providers", key: "nav.providers", icon: Activity },
      { to: "/operations", key: "nav.operations", icon: ShieldAlert },
      { to: "/mcp", key: "nav.mcp", icon: Plug },
    ],
  },
  {
    id: "knowledge",
    key: "nav.group.knowledge",
    items: [
      { to: "/knowledge", key: "nav.knowledge", icon: BookOpen },
      { to: "/memory", key: "nav.memory", icon: Brain },
    ],
  },
  { id: "system", key: "nav.group.system", items: [{ to: "/settings", key: "nav.settings", icon: Settings }] },
];

/** The group that owns a path (the one to keep open so the current page is never hidden). */
export function groupOf(pathname: string): string | null {
  for (const g of NAV_GROUPS)
    for (const i of g.items) if (i.end ? pathname === i.to : pathname === i.to || pathname.startsWith(`${i.to}/`)) return g.id;
  return null;
}
