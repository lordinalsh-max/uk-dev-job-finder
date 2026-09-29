import { useQuery } from "@tanstack/react-query";

import { api } from "../api/client";

export function useHealth() {
  return useQuery({
    queryKey: ["health"],
    queryFn: async () => {
      const { data, response } = await api.GET("/health");
      if (!data) throw new Error(`Health check failed: HTTP ${String(response.status)}`);
      return data;
    },
    refetchInterval: 30_000,
  });
}
