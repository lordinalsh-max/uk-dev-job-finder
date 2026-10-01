import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "../api/client";
import type { JobFilters, JobStatus, Preferences } from "../api/types";

export function useJobs(filters: JobFilters) {
  return useQuery({
    queryKey: ["jobs", filters],
    queryFn: async () => {
      const { data, response } = await api.GET("/jobs", { params: { query: filters } });
      if (!data) throw new Error(`Loading jobs failed: HTTP ${String(response.status)}`);
      return data;
    },
    placeholderData: keepPreviousData,
  });
}

export function useJob(id: number) {
  return useQuery({
    queryKey: ["job", id],
    queryFn: async () => {
      const { data, response } = await api.GET("/jobs/{job_id}", {
        params: { path: { job_id: id } },
      });
      if (!data) throw new Error(`Loading job failed: HTTP ${String(response.status)}`);
      return data;
    },
  });
}

export function useUpdateJob(id: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (update: { status?: JobStatus; notes?: string }) => {
      const { data, response } = await api.PATCH("/jobs/{job_id}", {
        params: { path: { job_id: id } },
        body: update,
      });
      if (!data) throw new Error(`Saving failed: HTTP ${String(response.status)}`);
      return data;
    },
    onSuccess: (job) => {
      queryClient.setQueryData(["job", id], job);
      void queryClient.invalidateQueries({ queryKey: ["jobs"] });
      void queryClient.invalidateQueries({ queryKey: ["applications"] });
    },
  });
}

export function usePreferences() {
  return useQuery({
    queryKey: ["preferences"],
    queryFn: async (): Promise<Preferences> => {
      const { data, response } = await api.GET("/preferences");
      if (!data) throw new Error(`Loading preferences failed: HTTP ${String(response.status)}`);
      return data;
    },
    staleTime: 60_000,
  });
}

/** Tech names from preferences, for highlighting matches. */
export function useTechPreferences() {
  const { data } = usePreferences();
  return {
    wanted: new Set([...(data?.must_have_tech ?? []), ...(data?.nice_to_have_tech ?? [])]),
    avoided: new Set(data?.avoid_tech ?? []),
  };
}
