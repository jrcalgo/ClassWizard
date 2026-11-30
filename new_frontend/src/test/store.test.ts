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

  it("a new plan auto-opens a single role, keeps several collapsed, and resets counts; several can be open", () => {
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
    expect(usePlanStore.getState().expandedRoles).toEqual(["r1"]);
    store.setTermCount("r1", 4);
    store.setPlan(plan(1), { keepView: true }); // same search, audit re-uploaded
    expect(usePlanStore.getState().termCounts).toEqual({ r1: 4 });
    store.setPlan(plan(2));
    expect(usePlanStore.getState()).toMatchObject({ expandedRoles: [], termCounts: {} });
    store.setRoleExpanded("r2", true);
    store.setRoleExpanded("r1", true);
    store.setRoleExpanded("r1", true); // no duplicates
    expect(usePlanStore.getState().expandedRoles).toEqual(["r2", "r1"]);
    store.setRoleExpanded("r2", false);
    expect(usePlanStore.getState().expandedRoles).toEqual(["r1"]);
    store.setTermCount("r1", 0);
    expect(usePlanStore.getState().termCounts.r1).toBe(1);
  });

  it("locks the graph view once the person arranges it, until the next search", () => {
    const plan = {
      prefs: { filename: "a.pdf", careers: [{ soc_code: "r1", title: "One" }], credits: 15, include_summer: true, priority: "Finish sooner" as const },
      recommendation: null,
      recommendError: null,
      searchId: null,
    };
    const store = usePlanStore.getState();
    store.setPlan(plan);
    expect(usePlanStore.getState().graphViewLocked).toBe(false); // auto-opening a single role does not lock
    store.setTermCount("r1", 2);
    expect(usePlanStore.getState().graphViewLocked).toBe(true);
    store.setPlan(plan, { keepView: true });
    expect(usePlanStore.getState().graphViewLocked).toBe(true);
    for (const act of [() => store.setRoleExpanded("r1", false), () => store.setExpandedRoles(["r1"]), () => store.lockGraphView()]) {
      store.setPlan(plan);
      act();
      expect(usePlanStore.getState().graphViewLocked).toBe(true);
    }
  });

  it("the Skill gaps button opens the panel on that career's group", () => {
    usePlanStore.setState({ resultsOpen: false, resultsTab: "recommended", openGapGroups: ["r2"], scrollToGap: null });
    usePlanStore.getState().showSkillGaps("r1");
    expect(usePlanStore.getState()).toMatchObject({
      resultsOpen: true,
      resultsTab: "gaps",
      openGapGroups: ["r2", "r1"],
      scrollToGap: "r1",
    });
    usePlanStore.getState().showSkillGaps("r1"); // no duplicate group
    expect(usePlanStore.getState().openGapGroups).toEqual(["r2", "r1"]);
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
