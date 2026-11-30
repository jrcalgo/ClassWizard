import { MAX_CAREERS } from "@/lib/plan";
import { usePlanStore } from "@/state/planStore";

describe("career selection", () => {
  beforeEach(() => usePlanStore.setState({ selectedCareers: {} }));

  it(`caps the selection at ${MAX_CAREERS}`, () => {
    const { toggleCareer } = usePlanStore.getState();
    for (let i = 0; i < MAX_CAREERS + 2; i++) toggleCareer({ soc_code: `c${i}`, title: `Career ${i}` }, true);
    expect(Object.keys(usePlanStore.getState().selectedCareers)).toHaveLength(MAX_CAREERS);
    toggleCareer({ soc_code: "c0", title: "Career 0" }, false);
    expect(Object.keys(usePlanStore.getState().selectedCareers)).toHaveLength(MAX_CAREERS - 1);
  });

  it("a new plan auto-opens a single role, keeps several collapsed, and resets counts", () => {
    const plan = (n: number) => ({
      prefs: {
        filename: "a.pdf",
        careers: [{ soc_code: "r1", title: "One" }, { soc_code: "r2", title: "Two" }].slice(0, n),
        credits: 15,
        include_summer: true,
        priority: "Finish sooner" as const,
      },
      recommendation: null,
      recommendError: null,
      searchId: null,
    });
    const store = usePlanStore.getState();
    store.setPlan(plan(1));
    expect(usePlanStore.getState().expandedRole).toBe("r1");
    store.setRoleCount("r1", 3);
    store.setPlan(plan(1), { keepView: true }); // same search, audit re-uploaded
    expect(usePlanStore.getState().roleCounts).toEqual({ r1: 3 });
    store.setPlan(plan(2));
    expect(usePlanStore.getState()).toMatchObject({ expandedRole: null, roleCounts: {} });
    store.setExpandedRole("r2");
    store.setExpandedRole("r1"); // one at a time
    expect(usePlanStore.getState().expandedRole).toBe("r1");
    store.setRoleCount("r1", 0);
    expect(usePlanStore.getState().roleCounts.r1).toBe(1);
  });

  it("clearAudit drops everything that depended on the audit", () => {
    usePlanStore.setState({ sessionId: "a".repeat(32), messages: [{ role: "assistant", content: "hi" }] });
    usePlanStore.getState().clearAudit();
    const state = usePlanStore.getState();
    expect(state.sessionId).toBeNull();
    expect(state.plan).toBeNull();
    expect(state.messages).toEqual([]);
  });
});
