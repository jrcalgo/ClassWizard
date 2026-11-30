import {
  Background,
  Controls,
  Handle,
  Position,
  ReactFlow,
  ReactFlowProvider,
  useReactFlow,
  type Edge,
  type Node,
  type NodeProps,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { ChevronUp, ChevronsDownUp, ChevronsUpDown, GraduationCap, Map as MapIcon, Minus, Plus, Target } from "lucide-react";
import { memo, useEffect, useMemo } from "react";

import { useConceptMapCourses } from "@/api/queries";
import { Button } from "@/components/ui/button";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { useRolePlans } from "@/features/plan/useRolePlans";
import { cn, mapKey } from "@/lib/utils";
import { usePlanStore } from "@/state/planStore";
import { useThemeStore } from "@/theme/theme";

import {
  buildSkillGraph,
  type CourseData,
  type GraphEdge,
  type PlanStatus,
  type RoleBoxData,
  type RoleData,
  type RoleInput,
  type TermData,
} from "./buildSkillGraph";

type CourseNode = Node<CourseData & { hasMap: boolean }, "course">;
type RoleNode = Node<RoleData, "role">;
type RoleBoxNode = Node<RoleBoxData, "roleBox">;
type TermNode = Node<TermData, "term">;

const handle = "!h-2 !w-2 !border-0 !bg-muted";

const CourseNodeView = memo(function CourseNodeView({ data }: NodeProps<CourseNode>) {
  const body = (
    <div
      className={cn(
        "h-[72px] w-[220px] rounded-[10px] border-[1.5px] bg-card-alt px-3 py-2 text-left shadow-sm transition-shadow",
        data.kind === "current" ? "border-green" : "border-gold",
        data.hasMap && "cursor-pointer hover:shadow-md hover:ring-2 hover:ring-green/40",
      )}
    >
      <div className="flex items-center gap-1.5">
        <span className="truncate text-[13px] font-bold">{data.label}</span>
        {data.hasMap && <MapIcon className="ml-auto h-3.5 w-3.5 shrink-0 text-muted" aria-hidden />}
      </div>
      {data.subtitle && <div className="truncate text-xs text-muted">{data.subtitle}</div>}
      {data.detail && <div className="mt-0.5 truncate text-[11px] font-medium text-muted">{data.detail}</div>}
      {data.kind === "needed" && <Handle type="target" position={Position.Left} className={handle} />}
      <Handle type="source" position={Position.Right} className={handle} />
    </div>
  );
  return (
    <Tooltip delayDuration={400}>
      <TooltipTrigger asChild>{body}</TooltipTrigger>
      <TooltipContent side="top">
        <div className="font-semibold">{data.label}</div>
        {data.subtitle && <div>{data.subtitle}</div>}
        <div className="text-muted">{data.hasMap ? "Open this course's concept map" : "No concept map for this course"}</div>
      </TooltipContent>
    </Tooltip>
  );
});

const RoleNodeView = memo(function RoleNodeView({ data }: NodeProps<RoleNode>) {
  return (
    <div
      className="flex h-[96px] w-[260px] cursor-pointer flex-col justify-center rounded-[12px] border-[1.5px] border-green bg-green px-3.5 py-2 text-left text-on-green shadow-sm transition-shadow hover:shadow-md hover:ring-2 hover:ring-green/40"
      title={data.sample ? undefined : `Show ${data.label}'s recommended courses`}
      data-testid="role-node"
    >
      <div className="flex items-center gap-1.5">
        <GraduationCap className="h-4 w-4 shrink-0" />
        <span className="truncate text-sm font-bold">{data.label}</span>
      </div>
      <div className="mt-1 truncate text-xs opacity-90">{data.courses}</div>
      {data.terms && <div className="truncate text-xs opacity-80">{data.terms}</div>}
      {data.skills && <div className="truncate text-xs opacity-80">{data.skills}</div>}
    </div>
  );
});

const RoleBoxView = memo(function RoleBoxView({ data, width, height }: NodeProps<RoleBoxNode>) {
  const setRoleExpanded = usePlanStore((s) => s.setRoleExpanded);
  const setTermCount = usePlanStore((s) => s.setTermCount);
  const showSkillGaps = usePlanStore((s) => s.showSkillGaps);
  const { timeline } = data;
  // Up to the plan's length; while the sequence loads, the count is just remembered.
  const canShowMore = data.termTotal === 0 ? false : data.terms < data.termTotal;
  return (
    <div
      className="relative rounded-[14px] border-2 border-green/70 bg-green/[0.04]"
      style={{ width, height }}
      role="group"
      aria-label={`${data.label} recommended courses`}
    >
      <div className="flex h-[48px] items-center gap-2 px-4">
        <GraduationCap className="h-4 w-4 shrink-0 text-green" />
        <span className="truncate text-sm font-bold">{data.label}</span>
        <div className="nodrag nopan ml-auto flex items-center gap-1 text-xs">
          <Button
            variant="outline"
            size="sm"
            className="mr-2 h-7 px-2 text-xs"
            aria-label={`Skill gaps for ${data.label}`}
            onClick={(e) => {
              e.stopPropagation();
              showSkillGaps(data.soc);
            }}
          >
            <Target /> Skill gaps
          </Button>
          <span className="text-muted">Semesters</span>
          <Button
            variant="ghost"
            size="icon"
            className="h-6 w-6"
            aria-label={`Show fewer semesters for ${data.label}`}
            disabled={data.terms <= 1}
            onClick={(e) => {
              e.stopPropagation();
              setTermCount(data.soc, data.terms - 1);
            }}
          >
            <Minus />
          </Button>
          <span className="w-5 text-center font-semibold tabular-nums">
            {data.termTotal ? Math.min(data.terms, data.termTotal) : data.terms}
          </span>
          <Button
            variant="ghost"
            size="icon"
            className="h-6 w-6"
            aria-label={`Show more semesters for ${data.label}`}
            disabled={!canShowMore}
            onClick={(e) => {
              e.stopPropagation();
              setTermCount(data.soc, data.terms + 1);
            }}
          >
            <Plus />
          </Button>
          <Button
            variant="ghost"
            size="icon"
            className="h-6 w-6"
            aria-label={`Collapse ${data.label}`}
            title="Collapse"
            onClick={(e) => {
              e.stopPropagation();
              setRoleExpanded(data.soc, false);
            }}
          >
            <ChevronUp />
          </Button>
        </div>
      </div>
      {timeline.x2 > timeline.x1 && (
        <div
          className="pointer-events-none absolute h-0.5 bg-green/50"
          style={{ top: timeline.y, left: timeline.x1, width: timeline.x2 - timeline.x1 }}
          aria-hidden
        />
      )}
    </div>
  );
});

const TermNodeView = memo(function TermNodeView({ data }: NodeProps<TermNode>) {
  return (
    <div className="flex w-[220px] flex-col items-start" data-testid="term-marker">
      <span
        className={cn("h-3 w-3 rounded-full border-2 border-green", data.pending ? "bg-card" : "bg-green")}
        aria-hidden
      />
      <span className={cn("mt-1 text-xs font-semibold", data.pending && "font-normal italic text-muted")}>
        {data.label}
      </span>
    </div>
  );
});

const nodeTypes = { course: CourseNodeView, role: RoleNodeView, roleBox: RoleBoxView, term: TermNodeView };

const EDGE_STYLE: Record<GraphEdge["kind"], { stroke: string; opacity: number; animated: boolean }> = {
  prerequisite: { stroke: "rgb(var(--cw-green))", opacity: 0.9, animated: true },
  inner: { stroke: "rgb(var(--cw-green))", opacity: 0.9, animated: true },
  "prerequisite-fallback": { stroke: "rgb(var(--cw-muted))", opacity: 0.45, animated: true },
  "inner-fallback": { stroke: "rgb(var(--cw-muted))", opacity: 0.45, animated: true },
};

/** Room for the legend along the top and the zoom controls at the bottom left. */
const FIT_PADDING = { top: "64px", right: "24px", bottom: "24px", left: "64px" } as const;

function statusOf(query: { isPending: boolean; isError: boolean; data?: unknown }, ready: boolean): PlanStatus {
  if (!ready) return "needs-audit";
  if (query.isError) return "error";
  if (query.data) return "ready";
  return "loading";
}

function GraphInner({ actions }: { actions?: React.ReactNode }) {
  const audit = usePlanStore((s) => s.audit);
  const expanded = usePlanStore((s) => s.expandedRoles);
  const setRoleExpanded = usePlanStore((s) => s.setRoleExpanded);
  const setExpandedRoles = usePlanStore((s) => s.setExpandedRoles);
  const openConceptMap = usePlanStore((s) => s.openConceptMap);
  const resolved = useThemeStore((s) => s.resolved);
  const { data: mapCourses } = useConceptMapCourses();
  const { roles, ready } = useRolePlans();
  const { fitView } = useReactFlow();

  const available = useMemo(() => new Set(mapCourses ?? []), [mapCourses]);
  const termCounts = usePlanStore((s) => s.termCounts);
  const inputs: RoleInput[] = roles.map(({ role, shown, query }) => ({
    role,
    shown,
    plan: query.data,
    status: statusOf(query, ready && shown.length > 0),
    terms: termCounts[role.soc_code],
  }));
  // Rebuild only when something the layout uses changes.
  const signature = JSON.stringify(
    inputs.map((i) => [
      i.role.soc_code,
      i.shown.map((r) => r.code),
      i.status,
      i.terms,
      i.plan?.sequence.terms,
      i.plan?.picks,
      i.plan?.credits,
      i.plan?.skill_gaps.skills_covered,
    ]),
  );
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const graph = useMemo(() => buildSkillGraph(inputs, audit, expanded), [signature, audit, expanded]);
  const unparsed = graph.edges.some((e) => e.kind.endsWith("fallback"));

  const { nodes, edges } = useMemo(() => {
    const flowNodes: Node[] = graph.nodes.map((node) => ({
      id: node.id,
      type: node.type,
      position: node.position,
      width: node.width,
      height: node.height,
      ...(node.parentId ? { parentId: node.parentId, extent: "parent" as const } : {}),
      data:
        node.type === "course"
          ? { ...node.data, hasMap: available.has(mapKey(node.data.code)) }
          : node.data,
      draggable: node.type !== "term",
      selectable: node.type !== "term",
      connectable: false,
      ...(node.type === "roleBox" ? { style: { zIndex: 0 } } : {}),
    }));
    const flowEdges: Edge[] = graph.edges.map((edge) => {
      const style = EDGE_STYLE[edge.kind];
      return {
        id: edge.id,
        source: edge.source,
        target: edge.target,
        type: "default",
        animated: style.animated,
        zIndex: 10, // above the role box, so lines into it stay visible
        style: { stroke: style.stroke, strokeWidth: 1.75, opacity: style.opacity },
      };
    });
    return { nodes: flowNodes, edges: flowEdges };
  }, [graph, available]);

  // Fit the graph to the screen while a new search settles (plans arriving reshape
  // the boxes). Once the person opens or closes a role, changes a count, pans or
  // zooms, the view stays where they put it until the next search.
  const viewLocked = usePlanStore((s) => s.graphViewLocked);
  const lockGraphView = usePlanStore((s) => s.lockGraphView);
  const layoutKey = graph.nodes.map((n) => `${n.id}@${n.position.x},${n.position.y}`).join("|");
  useEffect(() => {
    if (viewLocked) return;
    const id = window.requestAnimationFrame(() => fitView({ padding: FIT_PADDING, duration: 250 }));
    return () => window.cancelAnimationFrame(id);
  }, [layoutKey, fitView, viewLocked]);

  return (
    <div className="relative h-full w-full">
      <ReactFlow
        nodes={nodes}
        edges={edges}
        nodeTypes={nodeTypes}
        colorMode={resolved}
        fitView
        fitViewOptions={{ padding: FIT_PADDING }}
        minZoom={0.15}
        maxZoom={2}
        nodesConnectable={false}
        proOptions={{ hideAttribution: true }}
        // `event` is null for programmatic moves (fitView); set for a person's pan or zoom.
        onMoveStart={(event) => {
          if (event) lockGraphView();
        }}
        onNodeClick={(_, node) => {
          if (node.type === "role") {
            const data = node.data as RoleData;
            if (!data.sample) setRoleExpanded(data.soc, true);
          } else if (node.type === "course") {
            const data = node.data as CourseNode["data"];
            if (data.hasMap) openConceptMap(mapKey(data.code));
          }
        }}
        aria-label="Skill graph: current courses and recommended courses for each career"
      >
        <Background gap={24} size={1} color="rgb(var(--cw-border))" />
        <Controls showInteractive={false} position="bottom-left" />
      </ReactFlow>

      <div className="pointer-events-none absolute inset-x-0 top-0 flex items-start justify-between gap-2 p-3">
        <div className="pointer-events-auto flex flex-wrap items-center gap-x-3 gap-y-1 rounded-btn border bg-card/90 px-3 py-1.5 text-xs text-muted shadow-sm backdrop-blur">
          <span className="flex items-center gap-1.5">
            <span className="inline-block h-2.5 w-2.5 rounded-sm border-[1.5px] border-green bg-card-alt" />
            Current courses
          </span>
          <span className="flex items-center gap-1.5">
            <span className="inline-block h-2.5 w-2.5 rounded-sm border-[1.5px] border-gold bg-card-alt" />
            Recommended courses
          </span>
          <span className="flex items-center gap-1.5">
            <span className="inline-block h-2.5 w-2.5 rounded-sm border-[1.5px] border-green bg-green" />
            Job role
          </span>
          <span className="flex items-center gap-1.5">
            <span className="inline-block w-4 border-t-2 border-dashed border-green" />
            Prerequisite{unparsed ? " (unparsed catalog links in grey)" : ""}
          </span>
          {graph.sample && <span className="font-semibold text-gold">Sample data</span>}
          {!graph.sample && expanded.length < roles.length && <span>Click a role to see its courses</span>}
        </div>
        <div className="pointer-events-auto flex flex-wrap items-center justify-end gap-2">
          {!graph.sample && roles.length > 1 && (
            <Button
              variant="outline"
              size="sm"
              className="shadow-sm"
              onClick={() =>
                setExpandedRoles(expanded.length === roles.length ? [] : roles.map((r) => r.role.soc_code))
              }
            >
              {expanded.length === roles.length ? <ChevronsDownUp /> : <ChevronsUpDown />}
              {expanded.length === roles.length ? "Collapse all" : "Expand all"}
            </Button>
          )}
          {actions}
        </div>
      </div>
    </div>
  );
}

export function SkillGraph({ actions }: { actions?: React.ReactNode }) {
  return (
    <ReactFlowProvider>
      <GraphInner actions={actions} />
    </ReactFlowProvider>
  );
}
