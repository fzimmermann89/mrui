import { useQuery } from "@tanstack/react-query";
import { fetchSession } from "@/api/session";
import { SignIn } from "@/components/SignIn";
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
import type { Job } from "@/types";
import { JobDetail } from "@/components/jobs/JobDetail";

// Root route with layout
const rootRoute = createRootRoute({
  component: RootComponent,
});

function RootComponent() {
  const [selection, setSelection] = useState<string | Job | null>(null);
  const session = useQuery({
    queryKey: ["session"],
    queryFn: fetchSession,
    retry: false,
  });
  if (session.isPending) return null;
  if (session.isError) return <p role="alert" className="p-4">Could not reach MRui</p>;
  if (session.data === false) return <SignIn />;
  const selectedJobId = typeof selection === "string" ? selection : selection?.id ?? null;

  return (
    <MainLayout username={session.data} selectedJobId={selectedJobId} onSelectJob={setSelection}>
      {typeof selection === "string" ? (
        <JobDetail key={selection} jobId={selection} onReconstruct={setSelection} />
      ) : (
        <NewJobForm key={selection?.id} source={selection} onSuccess={setSelection} />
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
