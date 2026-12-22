"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { useApi } from "@/lib/auth";
import type { Role } from "./business-schemas";
import type { CallOptions, RouteName, RouteResult } from "./routes";

const ROOT = "business";

export function useBusiness<N extends RouteName>(
  name: N,
  { id, enabled = true, refetchInterval }: { id?: string; enabled?: boolean; refetchInterval?: number | false } = {},
) {
  const api = useApi();
  return useQuery<RouteResult<N>>({
    queryKey: [ROOT, name, id ?? ""],
    queryFn: () => api.call(name, { id }),
    enabled,
    refetchInterval,
  });
}

/** A change to business data. Refreshes everything shown, and reports failures as a toast. */
export function useBusinessChange<N extends RouteName>(name: N, success?: string) {
  const api = useApi();
  const queries = useQueryClient();
  return useMutation<RouteResult<N>, Error, CallOptions>({
    mutationFn: (options) => api.call(name, options),
    onSuccess: () => success && toast.success(success),
    onError: (error) => toast.error(error.message),
    onSettled: () => queries.invalidateQueries({ queryKey: [ROOT] }),
  });
}

const RANK: Role[] = ["viewer", "reviewer", "manager", "admin"];

/** Whether to show a control. The API checks the role again on every request. */
export function useCan(role: Role): boolean {
  const { data } = useBusiness("me");
  return !!data && RANK.indexOf(data.role) >= RANK.indexOf(role);
}
