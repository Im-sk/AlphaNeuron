import React from "react";
import ReactDOM from "react-dom/client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import App from "./App";
import { RootErrorBoundary } from "./RootErrorBoundary";
import { ThemeProvider } from "./theme/ThemeProvider";
import { ServerStatusProvider } from "./lib/serverStatus";
import "./index.css";

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      refetchOnWindowFocus: false,
      retry: 1,
      staleTime: 30_000,
    },
  },
});

const rootEl = document.getElementById("root");
if (!rootEl) {
  throw new Error('Missing #root — check index.html');
}

ReactDOM.createRoot(rootEl).render(
  <React.StrictMode>
    <RootErrorBoundary>
      <ThemeProvider>
        {/* ServerStatusProvider must be inside ThemeProvider so MaintenancePage can read theme */}
        <ServerStatusProvider>
          <QueryClientProvider client={queryClient}>
            <App />
          </QueryClientProvider>
        </ServerStatusProvider>
      </ThemeProvider>
    </RootErrorBoundary>
  </React.StrictMode>
);
