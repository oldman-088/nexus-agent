import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createHashRouter, Navigate, RouterProvider } from "react-router";
import { Layout } from "@/app/Layout";
import { RouteError } from "@/app/RouteError";
import { useDocumentLocale } from "@/app/useDocumentLocale";
import { AgentEditPage } from "@/features/agents/AgentEditPage";
import { AgentsPage } from "@/features/agents/AgentsPage";
import { ApprovalsPage } from "@/features/approvals/ApprovalsPage";
import { AuthGate } from "@/features/auth/AuthGate";
import { useBridgeEvents } from "@/features/bridge/hooks/useBridgeEvents";
import { ChatPage } from "@/features/chat/ChatPage";
import { ConnectionsPage } from "@/features/connections/ConnectionsPage";
import { DashboardPage } from "@/features/dashboard/DashboardPage";
import { useEventSocket } from "@/features/events/useEventSocket";
import { RunDetailPage } from "@/features/runs/RunDetailPage";
import { RunsPage } from "@/features/runs/RunsPage";
import { SettingsPage } from "@/features/settings/SettingsPage";

const queryClient = new QueryClient({
  defaultOptions: { queries: { staleTime: 30_000, retry: 1, refetchOnWindowFocus: false } },
});

// Hash routing works the same from the Vite server, `vite preview` and Electron's app:// protocol.
const router = createHashRouter([
  {
    element: <Layout />,
    errorElement: <RouteError />,
    children: [
      { index: true, element: <DashboardPage /> },
      { path: "agents", element: <AgentsPage /> },
      { path: "agents/new", element: <AgentEditPage /> },
      { path: "agents/:id", element: <AgentEditPage /> },
      { path: "chat", element: <ChatPage /> },
      { path: "runs", element: <RunsPage /> },
      { path: "runs/:id", element: <RunDetailPage /> },
      { path: "approvals", element: <ApprovalsPage /> },
      { path: "connections", element: <ConnectionsPage /> },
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
