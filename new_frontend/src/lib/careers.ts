import type { Occupation, OccupationGroup } from "@/api/types";

/** Groups whose titles match `query` (case-insensitive), keeping only matching careers. */
export function filterGroups(groups: OccupationGroup[], query: string): OccupationGroup[] {
  const q = query.trim().toLowerCase();
  if (!q) return groups;
  const keep = (list: Occupation[] = []) => list.filter((o) => o.title.toLowerCase().includes(q));
  const out: OccupationGroup[] = [];
  for (const group of groups) {
    if (group.subgroups) {
      const subgroups = group.subgroups
        .map((s) => ({ ...s, occupations: keep(s.occupations) }))
        .filter((s) => s.occupations.length);
      if (subgroups.length) out.push({ ...group, subgroups });
    } else {
      const occupations = keep(group.occupations);
      if (occupations.length) out.push({ ...group, occupations });
    }
  }
  return out;
}

export function groupCount(group: OccupationGroup): number {
  return group.subgroups
    ? group.subgroups.reduce((n, s) => n + s.occupations.length, 0)
    : (group.occupations?.length ?? 0);
}
