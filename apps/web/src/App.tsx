import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createHashRouter, Navigate, RouterProvider } from "react-router";
import { Layout } from "@/app/Layout";
import { RouteError } from "@/app/RouteError";
import { useDocumentLocale } from "@/app/useDocumentLocale";
import { useBridgeEvents } from "@/features/bridge/hooks/useBridgeEvents";
import { ConnectionsPage } from "@/features/connections/ConnectionsPage";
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
      { index: true, element: <Navigate to="/connections" replace /> },
      { path: "connections", element: <ConnectionsPage /> },
      { path: "settings", element: <SettingsPage /> },
      { path: "*", element: <Navigate to="/connections" replace /> },
    ],
  },
]);

function Root() {
  useDocumentLocale();
  useBridgeEvents();
  return <RouterProvider router={router} />;
}

export function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <Root />
    </QueryClientProvider>
  );
}
