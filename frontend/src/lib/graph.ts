import type { Provider } from "../api/types";

export interface GraphJobInput {
  id: string;
  name: string;
  stage: string;
  needs: string[];
}

export interface GraphNode<J extends GraphJobInput = GraphJobInput> {
  id: string;
  x: number;
  y: number;
  width: number;
  height: number;
  job: J;
}

export interface GraphEdge {
  id: string;
  from: string;
  to: string;
  d: string;
}

export interface GraphHeader {
  label: string;
  x: number;
  y: number;
  width: number;
}

export interface GraphLayout<J extends GraphJobInput = GraphJobInput> {
  /** `stages`: one column per stage (GitLab). `lanes`: one column per dependency level (GitHub). */
  mode: "stages" | "lanes";
  width: number;
  height: number;
  nodes: GraphNode<J>[];
  edges: GraphEdge[];
  headers: GraphHeader[];
}

export const NODE_W = 208;
export const NODE_H = 52;
const GAP_X = 72;
const GAP_Y = 14;
const PAD = 20;
const HEAD_H = 32;

/** Dependency depth of each job (0 = no needs). Unknown needs are ignored; cycles are cut. */
function levels(jobs: GraphJobInput[]): Map<string, number> {
  const byId = new Map(jobs.map((j) => [j.id, j]));
  const memo = new Map<string, number>();
  const visiting = new Set<string>();
  const depth = (id: string): number => {
    const known = memo.get(id);
    if (known !== undefined) return known;
    if (visiting.has(id)) return 0;
    visiting.add(id);
    const needs = (byId.get(id)?.needs ?? []).filter((n) => byId.has(n));
    const d = needs.length ? Math.max(...needs.map(depth)) + 1 : 0;
    visiting.delete(id);
    memo.set(id, d);
    return d;
  };
  for (const j of jobs) depth(j.id);
  return memo;
}

export function layoutPipeline<J extends GraphJobInput>(
  jobs: J[],
  opts: { provider?: Provider; stages?: string[] } = {},
): GraphLayout<J> {
  const mode = opts.provider === "github" ? "lanes" : "stages";
  let columns: { label: string; jobs: J[] }[];
  if (mode === "stages") {
    const order = [...(opts.stages ?? [])];
    for (const j of jobs) if (!order.includes(j.stage)) order.push(j.stage);
    columns = order
      .map((label) => ({ label, jobs: jobs.filter((j) => j.stage === label) }))
      .filter((c) => c.jobs.length > 0);
  } else {
    const depth = levels(jobs);
    const max = Math.max(-1, ...depth.values());
    columns = Array.from({ length: max + 1 }, (_, i) => ({
      label: i === 0 ? "Start" : `Level ${i + 1}`,
      jobs: jobs.filter((j) => depth.get(j.id) === i),
    })).filter((c) => c.jobs.length > 0);
  }

  const nodes: GraphNode<J>[] = [];
  const headers: GraphHeader[] = [];
  columns.forEach((col, ci) => {
    const x = PAD + ci * (NODE_W + GAP_X);
    headers.push({ label: col.label, x, y: PAD, width: NODE_W });
    col.jobs.forEach((job, ri) => {
      nodes.push({
        id: job.id,
        x,
        y: PAD + HEAD_H + ri * (NODE_H + GAP_Y),
        width: NODE_W,
        height: NODE_H,
        job,
      });
    });
  });

  const pos = new Map(nodes.map((n) => [n.id, n]));
  const edges: GraphEdge[] = [];
  for (const node of nodes) {
    for (const need of node.job.needs) {
      const from = pos.get(need);
      if (!from || from === node) continue;
      const x1 = from.x + from.width;
      const y1 = from.y + from.height / 2;
      const x2 = node.x;
      const y2 = node.y + node.height / 2;
      const mid = Math.max(24, (x2 - x1) / 2);
      edges.push({
        id: `${need}->${node.id}`,
        from: need,
        to: node.id,
        d: `M${x1},${y1} C${x1 + mid},${y1} ${x2 - mid},${y2} ${x2},${y2}`,
      });
    }
  }

  const tallest = Math.max(0, ...columns.map((c) => c.jobs.length));
  return {
    mode,
    nodes,
    edges,
    headers,
    width: PAD * 2 + columns.length * NODE_W + Math.max(0, columns.length - 1) * GAP_X,
    height: PAD * 2 + HEAD_H + tallest * NODE_H + Math.max(0, tallest - 1) * GAP_Y,
  };
}
