import { useQuery } from "@tanstack/react-query";

import { api } from "../api/client";

export function useSystemStatus() {
  return useQuery({
    queryKey: ["system-status"],
    queryFn: async () => {
      const { data, response } = await api.GET("/system/status");
      if (!data) throw new Error(`Loading status failed: HTTP ${String(response.status)}`);
      return data;
    },
    refetchInterval: 60_000,
  });
}
