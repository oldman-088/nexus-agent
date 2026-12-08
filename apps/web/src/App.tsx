import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { lazy, type ReactElement, Suspense } from "react";
import { createHashRouter, Navigate, RouterProvider } from "react-router";
import { Layout } from "@/app/Layout";
import { RouteError } from "@/app/RouteError";
import { LoadingRows } from "@/components/ui/States";
import { useDocumentLocale } from "@/app/useDocumentLocale";
import { AgentEditPage } from "@/features/agents/AgentEditPage";
import { AgentsPage } from "@/features/agents/AgentsPage";
import { ApprovalsPage } from "@/features/approvals/ApprovalsPage";
import { AuthGate } from "@/features/auth/AuthGate";
import { useBridgeEvents } from "@/features/bridge/hooks/useBridgeEvents";
import { ChatPage } from "@/features/chat/ChatPage";
import { ConnectionsPage } from "@/features/connections/ConnectionsPage";
import { OperationsPage } from "@/features/operations/OperationsPage";
import { ProvidersPage } from "@/features/providers/ProvidersPage";
import { DashboardPage } from "@/features/dashboard/DashboardPage";
import { useEventSocket } from "@/features/events/useEventSocket";
import { RunDetailPage } from "@/features/runs/RunDetailPage";
import { RunsPage } from "@/features/runs/RunsPage";
import { SettingsPage } from "@/features/settings/SettingsPage";
import { CommandBridgePage } from "@/features/bridge-room/CommandBridgePage";
import { MissionsPage } from "@/features/missions/MissionsPage";
import { PrsPage } from "@/features/prs/PrsPage";
import { TeamsPage } from "@/features/teams/TeamsPage";

// The graph libraries (xyflow, dagre) are only needed on these two screens.
const MissionDetailPage = lazy(() => import("@/features/missions/MissionDetailPage").then((m) => ({ default: m.MissionDetailPage })));
const StudioPage = lazy(() => import("@/features/workflows/StudioPage").then((m) => ({ default: m.StudioPage })));
const WorkflowsPage = lazy(() => import("@/features/workflows/WorkflowsPage").then((m) => ({ default: m.WorkflowsPage })));
const WorkspacePage = lazy(() => import("@/features/workspace/WorkspacePage").then((m) => ({ default: m.WorkspacePage })));
const WorkspacesPage = lazy(() => import("@/features/workspace/WorkspacesPage").then((m) => ({ default: m.WorkspacesPage })));
const KnowledgePage = lazy(() => import("@/features/knowledge/KnowledgePage").then((m) => ({ default: m.KnowledgePage })));
const MemoryPage = lazy(() => import("@/features/memory/MemoryPage").then((m) => ({ default: m.MemoryPage })));
const McpPage = lazy(() => import("@/features/mcp/McpPage").then((m) => ({ default: m.McpPage })));
const SchedulesPage = lazy(() => import("@/features/schedules/SchedulesPage").then((m) => ({ default: m.SchedulesPage })));
const ObservabilityPage = lazy(() => import("@/features/observability/ObservabilityPage").then((m) => ({ default: m.ObservabilityPage })));
const AuditPage = lazy(() => import("@/features/audit/AuditPage").then((m) => ({ default: m.AuditPage })));
const OrgMapPage = lazy(() => import("@/features/orgmap/OrgMapPage").then((m) => ({ default: m.OrgMapPage })));
const later = (el: ReactElement): ReactElement => <Suspense fallback={<LoadingRows />}>{el}</Suspense>;

const queryClient = new QueryClient({
  defaultOptions: { queries: { staleTime: 30_000, retry: 1, refetchOnWindowFocus: false } },
});

// Hash routing works the same from the Vite server, `vite preview` and Electron's app:// protocol.
const router = createHashRouter([
  {
    element: <Layout />,
    errorElement: <RouteError />,
    children: [
      // The manager chat is home. /chat still works (links and bookmarks); the Command Center moved to /dashboard.
      { index: true, element: <ChatPage /> },
      { path: "dashboard", element: <DashboardPage /> },
      { path: "agents", element: <AgentsPage /> },
      { path: "agents/new", element: <AgentEditPage /> },
      { path: "agents/:id", element: <AgentEditPage /> },
      { path: "teams", element: <TeamsPage /> },
      { path: "missions", element: <MissionsPage /> },
      { path: "missions/:id", element: later(<MissionDetailPage />) },
      { path: "bridge", element: <CommandBridgePage /> },
      { path: "pull-requests", element: <PrsPage /> },
      { path: "org-map", element: later(<OrgMapPage />) },
      { path: "workflows", element: later(<WorkflowsPage />) },
      { path: "workflows/:id", element: later(<StudioPage />) },
      { path: "workspaces", element: later(<WorkspacesPage />) },
      { path: "workspaces/:id", element: later(<WorkspacePage />) },
      { path: "knowledge", element: later(<KnowledgePage />) },
      { path: "memory", element: later(<MemoryPage />) },
      { path: "mcp", element: later(<McpPage />) },
      { path: "schedules", element: later(<SchedulesPage />) },
      { path: "observability", element: later(<ObservabilityPage />) },
      { path: "audit", element: later(<AuditPage />) },
      { path: "chat", element: <ChatPage /> },
      { path: "runs", element: <RunsPage /> },
      { path: "runs/:id", element: <RunDetailPage /> },
      { path: "approvals", element: <ApprovalsPage /> },
      { path: "connections", element: <ConnectionsPage /> },
      { path: "providers", element: <ProvidersPage /> },
      { path: "operations", element: <OperationsPage /> },
      { path: "settings", element: <SettingsPage /> },
      { path: "*", element: <Navigate to="/" replace /> },
    ],
  },
]);

function Live() {
  useBridgeEvents();
  useEventSocket();
  return <RouterProvider router={router} />;
}

function Root() {
  useDocumentLocale();
  return (
    <AuthGate>
      <Live />
    </AuthGate>
  );
}

export function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <Root />
    </QueryClientProvider>
  );
}
