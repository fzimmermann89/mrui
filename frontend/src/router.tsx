import { useState } from "react";
import {
  Outlet,
  RouterProvider,
  createRootRoute,
  createRoute,
  createRouter,
} from "@tanstack/react-router";
import { MainLayout } from "@/components/layout/MainLayout";
import { NewJobForm } from "@/components/jobs/NewJobForm";
import { JobDetail } from "@/components/jobs/JobDetail";

// Root route with layout
const rootRoute = createRootRoute({
  component: RootComponent,
});

function RootComponent() {
  const [selectedJobId, setSelectedJobId] = useState<string | null>(null);

  return (
    <MainLayout selectedJobId={selectedJobId} onSelectJob={setSelectedJobId}>
      {selectedJobId ? (
        <JobDetail key={selectedJobId} jobId={selectedJobId} />
      ) : (
        <NewJobForm onSuccess={setSelectedJobId} />
      )}
      <Outlet />
    </MainLayout>
  );
}

// Index route
const indexRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/",
  component: () => null, // Content handled by RootComponent state
});

const routeTree = rootRoute.addChildren([indexRoute]);

// eslint-disable-next-line react-refresh/only-export-components
export const router = createRouter({ routeTree });

declare module "@tanstack/react-router" {
  interface Register {
    router: typeof router;
  }
}

export function AppRouterProvider() {
  return <RouterProvider router={router} />;
}
