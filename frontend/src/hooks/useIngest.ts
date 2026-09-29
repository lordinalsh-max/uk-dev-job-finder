import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef } from "react";

import { api } from "../api/client";

/** Latest ingest runs. Polls quickly while a fetch is running, slowly otherwise. */
export function useIngestRuns() {
  const queryClient = useQueryClient();
  const query = useQuery({
    queryKey: ["ingest-runs"],
    queryFn: async () => {
      const { data, response } = await api.GET("/ingest/runs", { params: { query: { limit: 10 } } });
      if (!data) throw new Error(`Loading fetch status failed: HTTP ${String(response.status)}`);
      return data;
    },
    refetchInterval: (q) => (q.state.data?.running ? 3_000 : 60_000),
  });

  // When a run finishes, the job list has changed.
  const wasRunning = useRef(false);
  const running = query.data?.running ?? false;
  useEffect(() => {
    if (wasRunning.current && !running) {
      void queryClient.invalidateQueries({ queryKey: ["jobs"] });
    }
    wasRunning.current = running;
  }, [running, queryClient]);

  return query;
}

export function useStartIngest() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async () => {
      const { data, response } = await api.POST("/ingest/run", { body: {} });
      if (response.status === 409) throw new Error("A fetch is already running");
      if (!data) throw new Error(`Starting fetch failed: HTTP ${String(response.status)}`);
      return data;
    },
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: ["ingest-runs"] });
    },
  });
}
