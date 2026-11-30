import { useInfiniteQuery, useQueries, useQuery, type QueryClient } from "@tanstack/react-query";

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

/** One /plan request: careers and the courses to plan for them. */
export interface PlanGroupRequest {
  socCodes: string[];
  courseCodes: string[];
}

/**
 * Sequence and skill gaps per group (one per role, plus the combined plan).
 * Needs the audit in this page's session: a reopened search waits until its
 * PDF is uploaded again. Each group has its own key, so changing one role's
 * course count refetches only that role.
 */
export function usePlanGroups(
  sessionId: string | null,
  prefs: PlanPrefs | null,
  groups: PlanGroupRequest[],
  enabled: boolean,
) {
  return useQueries({
    queries: groups.map((group) => ({
      queryKey: keys.planDetails([
        sessionId,
        group.socCodes,
        group.courseCodes,
        prefs?.credits,
        prefs?.include_summer,
        prefs?.priority,
      ]),
      queryFn: () => endpoints.postPlan(sessionId as string, group.socCodes, group.courseCodes, prefs as PlanPrefs),
      enabled: enabled && Boolean(sessionId && prefs && group.socCodes.length && group.courseCodes.length),
      staleTime: Infinity,
      retry: 1,
    })),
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
