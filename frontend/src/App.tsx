import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { BrowserRouter, Link, Route, Routes } from "react-router";
import { ApiError } from "./api/client";
import { connectGlobalEvents } from "./api/events";
import { RunDialogProvider } from "./components/RunDialog";
import { Shell } from "./components/Shell";
import { EmptyState, ToastProvider } from "./components/ui";
import { DashboardPage } from "./features/dashboard/DashboardPage";
import { DebugPage } from "./features/debug/DebugPage";
import { ExplorePage } from "./features/explore/ExplorePage";
import { RepositoriesPage } from "./features/repositories/RepositoriesPage";
import { RepositoryDetailPage } from "./features/repositories/RepositoryDetailPage";
import { RunDetailPage } from "./features/runs/RunDetailPage";
import { RunsPage } from "./features/runs/RunsPage";
import { SettingsPage } from "./features/settings/SettingsPage";
import { SetupGate } from "./features/setup/SetupGate";

export function makeQueryClient() {
  return new QueryClient({
    defaultOptions: {
      queries: {
        staleTime: 5_000,
        refetchOnWindowFocus: true,
        retry: (count, error) =>
          !(error instanceof ApiError && error.status >= 400 && error.status < 500) && count < 2,
      },
    },
  });
}

function NotFound() {
  return (
    <EmptyState
      title="Page not found"
      action={
        <Link className="btn btn-primary btn-md" to="/">
          Back to dashboard
        </Link>
      }
    >
      That route does not exist.
    </EmptyState>
  );
}

function LiveEvents({ client }: { client: QueryClient }) {
  useEffect(() => connectGlobalEvents(client), [client]);
  return null;
}

export default function App({
  client: provided,
  live = true,
}: {
  client?: QueryClient;
  live?: boolean;
}) {
  const [client] = useState(() => provided ?? makeQueryClient());
  return (
    <QueryClientProvider client={client}>
      <BrowserRouter>
        <ToastProvider>
          <RunDialogProvider>
            <SetupGate>
              {live && <LiveEvents client={client} />}
              <Routes>
                <Route element={<Shell />}>
                  <Route index element={<DashboardPage />} />
                  <Route path="runs" element={<RunsPage />} />
                  <Route path="runs/:id" element={<RunDetailPage />} />
                  <Route path="repositories" element={<RepositoriesPage />} />
                  <Route path="repositories/:id" element={<RepositoryDetailPage />} />
                  <Route path="explore" element={<ExplorePage />} />
                  <Route path="debug" element={<DebugPage />} />
                  <Route path="settings" element={<SettingsPage />} />
                  <Route path="*" element={<NotFound />} />
                </Route>
              </Routes>
            </SetupGate>
          </RunDialogProvider>
        </ToastProvider>
      </BrowserRouter>
    </QueryClientProvider>
  );
}
