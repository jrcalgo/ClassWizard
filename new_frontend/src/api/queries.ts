import { useInfiniteQuery, useQuery, type QueryClient } from "@tanstack/react-query";

import * as endpoints from "./endpoints";
import type { PlanPrefs } from "./types";

export const keys = {
  config: ["config"] as const,
  me: ["me"] as const,
  occupations: ["occupations"] as const,
  conceptCourses: ["concept-maps"] as const,
  conceptMap: (code: string) => ["concept-maps", code] as const,
  searches: ["me", "searches"] as const,
  activity: ["me", "activity"] as const,
  planDetails: (parts: unknown[]) => ["plan-details", ...parts] as const,
};

export function useConfig() {
  return useQuery({ queryKey: keys.config, queryFn: endpoints.getConfig, staleTime: Infinity, retry: 1 });
}

export function useMe() {
  return useQuery({
    queryKey: keys.me,
    queryFn: endpoints.getMe,
    staleTime: 60_000,
    select: (data) => data.user,
  });
}

export function useOccupations() {
  return useQuery({ queryKey: keys.occupations, queryFn: endpoints.getOccupations, staleTime: 300_000 });
}

export function useConceptMapCourses() {
  return useQuery({
    queryKey: keys.conceptCourses,
    queryFn: endpoints.getConceptMapCourses,
    staleTime: Infinity,
    select: (data) => data.courses,
  });
}

export function useConceptMap(code: string | null) {
  return useQuery({
    queryKey: keys.conceptMap(code ?? ""),
    queryFn: () => endpoints.getConceptMap(code as string),
    enabled: Boolean(code),
    staleTime: Infinity,
  });
}

/**
 * Sequence and skill gaps for the plan on screen. Needs the audit in this
 * page's session: a reopened search waits until its PDF is uploaded again.
 */
export function usePlanDetails(sessionId: string | null, prefs: PlanPrefs | null, courseCodes: string[], enabled: boolean) {
  const socCodes = (prefs?.careers ?? []).map((c) => c.soc_code);
  return useQuery({
    queryKey: keys.planDetails([sessionId, socCodes, courseCodes, prefs?.credits, prefs?.include_summer, prefs?.priority]),
    queryFn: () => endpoints.postPlan(sessionId as string, socCodes, courseCodes, prefs as PlanPrefs),
    enabled: enabled && Boolean(sessionId && prefs && socCodes.length && courseCodes.length),
    staleTime: Infinity,
    retry: 1,
  });
}

export function useSearches(enabled: boolean, limit = 30) {
  return useQuery({
    queryKey: [...keys.searches, limit],
    queryFn: () => endpoints.listSearches(limit),
    enabled,
    select: (data) => data.searches,
  });
}

export function useActivity(enabled: boolean) {
  return useInfiniteQuery({
    queryKey: keys.activity,
    queryFn: ({ pageParam }) => endpoints.listActivity(pageParam),
    initialPageParam: undefined as number | undefined,
    getNextPageParam: (last) => last.next_before ?? undefined,
    enabled,
  });
}

/**
 * Forget the signed-in user without detaching mounted components: removing
 * queries that still have observers leaves those components on a stale copy.
 */
export function markSignedOut(queryClient: QueryClient) {
  queryClient.setQueryData(keys.me, { user: null });
  void queryClient.resetQueries({ predicate: (q) => q.queryKey[0] === "me" && q.queryKey.length > 1 });
}
