import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";

import { api } from "../api/client";
import type { Preferences } from "../api/types";
import { describeError } from "../lib/apiError";

export function useDebounced<T>(value: T, delayMs: number): T {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => {
      setDebounced(value);
    }, delayMs);
    return () => {
      clearTimeout(timer);
    };
  }, [value, delayMs]);
  return debounced;
}

export function useTechNames() {
  return useQuery({
    queryKey: ["tech-names"],
    queryFn: async () => {
      const { data, response } = await api.GET("/preferences/tech");
      if (!data) throw new Error(`Loading tech names failed: HTTP ${String(response.status)}`);
      return data.names;
    },
    staleTime: Infinity,
  });
}

/** How many current jobs would pass `draft`. Nothing is saved. */
export function usePreview(draft: Preferences) {
  const body = useDebounced(draft, 500);
  return useQuery({
    queryKey: ["preferences-preview", body],
    queryFn: async () => {
      const { data, error, response } = await api.POST("/preferences/preview", { body });
      if (!data) throw new Error(describeError(error, response.status));
      return data;
    },
    placeholderData: keepPreviousData,
    retry: false,
  });
}

export function useSavePreferences() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (prefs: Preferences) => {
      const { data, error, response } = await api.PUT("/preferences", { body: prefs });
      if (!data) throw new Error(describeError(error, response.status));
      return data;
    },
    onSuccess: async () => {
      // Every score changed. Wait for the saved (geocoded) preferences before resetting the form.
      void queryClient.invalidateQueries({ queryKey: ["jobs"] });
      void queryClient.invalidateQueries({ queryKey: ["job"] });
      void queryClient.invalidateQueries({ queryKey: ["applications"] });
      await queryClient.invalidateQueries({ queryKey: ["preferences"] });
    },
  });
}

/** Check an imported document and fill in defaults, without saving. */
export function useValidatePreferences() {
  return useMutation({
    mutationFn: async (document: unknown) => {
      const { data, error, response } = await api.POST("/preferences/validate", {
        body: document as Preferences,
      });
      if (!data) throw new Error(describeError(error, response.status));
      return data;
    },
  });
}
