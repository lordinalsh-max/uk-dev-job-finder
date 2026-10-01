import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "../api/client";
import type { ApplicationUpdate } from "../api/types";

function fail(what: string, status: number, detail?: unknown): never {
  const message =
    detail && typeof detail === "object" && "detail" in detail && typeof detail.detail === "string"
      ? detail.detail
      : `HTTP ${String(status)}`;
  throw new Error(`${what}: ${message}`);
}

/** Everything that shows application state, refreshed after any change. */
function useInvalidateTracker() {
  const queryClient = useQueryClient();
  return (jobId?: number) => {
    void queryClient.invalidateQueries({ queryKey: ["applications"] });
    void queryClient.invalidateQueries({ queryKey: ["jobs"] });
    if (jobId != null) void queryClient.invalidateQueries({ queryKey: ["job", jobId] });
  };
}

export function useApplications() {
  return useQuery({
    queryKey: ["applications"],
    queryFn: async () => {
      const { data, response } = await api.GET("/applications");
      if (!data) fail("Loading tracker failed", response.status);
      return data;
    },
  });
}

export function useStartApplication() {
  const invalidate = useInvalidateTracker();
  return useMutation({
    mutationFn: async (jobId: number) => {
      const { data, response } = await api.POST("/applications", { body: { job_id: jobId } });
      if (!data) fail("Adding to tracker failed", response.status);
      return data;
    },
    onSuccess: (card) => {
      invalidate(card.job.id);
    },
  });
}

export function useUpdateApplication() {
  const invalidate = useInvalidateTracker();
  return useMutation({
    mutationFn: async ({ id, update }: { id: number; update: ApplicationUpdate }) => {
      const { data, error, response } = await api.PATCH("/applications/{application_id}", {
        params: { path: { application_id: id } },
        body: update,
      });
      if (!data) fail("Saving failed", response.status, error);
      return data;
    },
    onSuccess: (card) => {
      invalidate(card.job.id);
    },
  });
}

export function useAids(jobId: number) {
  return useQuery({
    queryKey: ["aids", jobId],
    queryFn: async () => {
      const { data, response } = await api.GET("/jobs/{job_id}/aids", {
        params: { path: { job_id: jobId } },
      });
      if (!data) fail("Loading application aids failed", response.status);
      return data;
    },
  });
}

export function useSetRequirementChecks(jobId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (checks: Record<string, boolean>) => {
      const { data, response } = await api.PUT("/jobs/{job_id}/requirement-checks", {
        params: { path: { job_id: jobId } },
        body: { checks },
      });
      if (!data) fail("Saving checklist failed", response.status);
      return data;
    },
    onSuccess: (aids) => {
      queryClient.setQueryData(["aids", jobId], aids);
    },
  });
}

export function useGeneratePlan(jobId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async () => {
      const { data, error, response } = await api.POST("/jobs/{job_id}/cover-letter-plan", {
        params: { path: { job_id: jobId } },
      });
      if (!data) fail("Couldn't generate a plan", response.status, error);
      return data;
    },
    onSuccess: (aids) => {
      queryClient.setQueryData(["aids", jobId], aids);
    },
  });
}
