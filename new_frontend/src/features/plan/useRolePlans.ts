import type { UseQueryResult } from "@tanstack/react-query";
import { useMemo } from "react";

import { usePlanGroups } from "@/api/queries";
import type { PlanDetails, Recommendation } from "@/api/types";
import { roleSets, type Role } from "@/lib/plan";
import { usePlanStore } from "@/state/planStore";

export interface RolePlan {
  role: Role;
  /** The role's degree plan, in selection order (required, choices, prerequisites, free electives). */
  shown: Recommendation[];
  query: UseQueryResult<PlanDetails>;
}

export interface RolePlans {
  roles: RolePlan[];
  /** The joint plan covering every role's gaps; only with 2+ roles. */
  combined: { courseCodes: string[]; query: UseQueryResult<PlanDetails> } | null;
  /** False on a reopened search until its PDF is uploaded again. */
  ready: boolean;
}

/**
 * Per-role recommendations and their /plan results (sequence and skill gaps),
 * shared by the graph and the results panel. React Query dedupes the requests.
 */
export function useRolePlans(): RolePlans {
  const plan = usePlanStore((s) => s.plan);
  const sessionId = usePlanStore((s) => s.sessionId);
  const sets = useMemo(
    () => roleSets(plan?.recommendation ?? null, plan?.prefs.careers ?? []).map((role) => ({ role, shown: role.rows })),
    [plan],
  );
  const joint = plan?.recommendation?.combined?.courses;
  const combinedCodes = useMemo(
    // Searches saved before joint plans: the union of the roles' plans.
    () => joint ?? [...new Set(sets.flatMap((s) => s.shown.map((r) => r.code)))],
    [joint, sets],
  );
  const groups = useMemo(() => {
    const perRole = sets.map((s) => ({ socCodes: [s.role.soc_code], courseCodes: s.shown.map((r) => r.code) }));
    return sets.length > 1
      ? [...perRole, { socCodes: sets.map((s) => s.role.soc_code), courseCodes: combinedCodes }]
      : perRole;
  }, [sets, combinedCodes]);

  const ready = Boolean(plan && !plan.needsAudit && !plan.recommendError);
  const queries = usePlanGroups(sessionId, plan?.prefs ?? null, groups, ready);

  return {
    roles: sets.map((s, i) => ({ ...s, query: queries[i] })),
    combined: sets.length > 1 ? { courseCodes: combinedCodes, query: queries[sets.length] } : null,
    ready,
  };
}
