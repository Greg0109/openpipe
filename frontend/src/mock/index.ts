/** In-memory mock of the OpenPipe API + SSE (dev only: `VITE_MOCK_API=1 npm run dev`). */
import type {
  DebugInfo,
  LogLine,
  PipelineDefinition,
  Repository,
  ResourceSample,
  ResourceSummary,
  Run,
  RunJob,
} from "../api/types";
import {
  browse,
  generateLogs,
  githubPipeline,
  gitlabPipeline,
  makeRuns,
  repositories,
  runJobs,
  settingsFields,
} from "./fixtures";

type Listener = (event: string, data: unknown) => void;

const db = {
  repos: structuredClone(repositories) as Repository[],
  runs: makeRuns(),
  values: { "setup.completed": false } as Record<string, unknown>,
  logs: new Map<string, LogLine[]>(),
};
const globalListeners = new Set<Listener>();
const runListeners = new Map<string, Set<Listener>>();

const delay = (ms = 120) => new Promise((r) => setTimeout(r, ms + Math.random() * 120));
const json = (data: unknown, status = 200) =>
  new Response(JSON.stringify(data), { status, headers: { "Content-Type": "application/json" } });
const err = (status: number, detail: string) => json({ detail }, status);
const defFor = (kind: string | null | undefined): PipelineDefinition =>
  kind === "gitlab" ? gitlabPipeline : githubPipeline;

function logsFor(run: Run): LogLine[] {
  let lines = db.logs.get(run.id);
  if (!lines) {
    const heavy = run.id.startsWith("heavy");
    lines = run.status === "queued" ? [] : generateLogs(run.id, run.jobs, heavy ? 52_000 : 120);
    db.logs.set(run.id, lines);
  }
  return lines;
}

function emitRun(run: Run) {
  for (const l of globalListeners) l("run", run);
  for (const l of runListeners.get(run.id) ?? []) l("run", run);
}

/** Drives a run through its jobs: status changes + streamed log lines. */
function simulate(run: Run, failAt: string | null = null) {
  const lines = logsFor(run);
  let seq = lines.length ? lines[lines.length - 1].seq : 0;
  const emitLog = (job: string | null, stream: LogLine["stream"], text: string) => {
    const line: LogLine = { seq: ++seq, ts: new Date().toISOString(), job, stream, text };
    lines.push(line);
    for (const l of runListeners.get(run.id) ?? []) l("log", line);
  };
  const order = [...run.jobs];
  const stageOrder = [...new Set(order.map((x) => x.stage))];
  order.sort((a, b) => stageOrder.indexOf(a.stage) - stageOrder.indexOf(b.stage));
  const remaining = new Map<string, number>();
  const started = Date.now();
  run.status = "running";
  run.started_at = new Date().toISOString();
  emitRun(run);
  emitLog(null, "system", "Run started");

  const timer = setInterval(() => {
    if (run.status === "cancelled") {
      clearInterval(timer);
      return;
    }
    const byId = new Map(run.jobs.map((x) => [x.id, x]));
    const ready = (jb: RunJob) =>
      jb.status === "pending" &&
      (jb.needs.length
        ? jb.needs.every((n) => ["success", "skipped"].includes(byId.get(n)?.status ?? "success"))
        : run.jobs
            .filter(
              (o) =>
                stageOrder.indexOf(o.stage) < stageOrder.indexOf(jb.stage) &&
                run.provider === "gitlab",
            )
            .every((o) => o.status === "success"));
    let changed = false;
    for (const jb of run.jobs) {
      if (ready(jb) && run.jobs.filter((x) => x.status === "running").length < 3) {
        jb.status = "running";
        jb.started_at = new Date().toISOString();
        remaining.set(jb.id, 14 + Math.floor(Math.random() * 14));
        emitLog(jb.id, "system", `[${jb.name}] job started`);
        changed = true;
      }
    }
    for (const jb of run.jobs.filter((x) => x.status === "running")) {
      const left = (remaining.get(jb.id) ?? 0) - 1;
      remaining.set(jb.id, left);
      const stepIdx = Math.min(jb.steps.length - 1, Math.floor(jb.steps.length * (1 - left / 28)));
      if (left % 7 === 0 && jb.steps[stepIdx])
        emitLog(jb.id, "stdout", `::group::\u001b[1m${jb.steps[stepIdx].name}\u001b[0m`);
      emitLog(
        jb.id,
        "stdout",
        `\u001b[36m[${jb.name}]\u001b[0m ${["Compiling crate", "running tests", "pulling layer", "uploading artifact"][left % 4]} \u001b[2m(${left})\u001b[0m`,
      );
      if (left <= 0) {
        const fail = failAt === jb.id;
        jb.status = fail ? "failed" : "success";
        jb.finished_at = new Date().toISOString();
        jb.duration_seconds = Math.round(
          (Date.now() - Date.parse(jb.started_at ?? jb.finished_at)) / 1000,
        );
        jb.steps = jb.steps.map((s) => ({ ...s, status: jb.status, duration_seconds: 3 }));
        if (fail)
          emitLog(jb.id, "stderr", "\u001b[1;31merror\u001b[0m: build failed (exit code 1)");
        emitLog(jb.id, "system", `[${jb.name}] ${jb.status}`);
        if (fail) for (const o of run.jobs) if (o.status === "pending") o.status = "skipped";
        changed = true;
      }
    }
    if (changed) emitRun(run);
    if (run.jobs.every((x) => !["pending", "running"].includes(x.status))) {
      clearInterval(timer);
      run.status = run.jobs.some((x) => x.status === "failed" && !x.id.includes("coverage"))
        ? "failed"
        : "success";
      run.finished_at = new Date().toISOString();
      run.duration_seconds = Math.round((Date.now() - started) / 1000);
      emitRun(run);
      for (const l of runListeners.get(run.id) ?? []) l("end", {});
    }
  }, 700);
}

function newRun(body: Record<string, string | undefined>): Run {
  const repo = db.repos.find((r) => r.id === body.repository_id);
  const def =
    repo?.id === "infra-gitlab" || body.url?.includes("gitlab") ? gitlabPipeline : githubPipeline;
  const id = crypto.randomUUID().replace(/-/g, "");
  const run: Run = {
    id,
    number: Math.max(...db.runs.map((r) => r.number)) + 1,
    repository_id: repo?.id ?? null,
    source: {
      kind: repo?.kind ?? (body.path ? "local" : "git"),
      url: repo?.url ?? body.url ?? null,
      path: repo?.path ?? body.path ?? null,
      ref: body.ref ?? "main",
    },
    commit: {
      sha: id.slice(0, 40).padEnd(40, "0"),
      short_sha: id.slice(0, 7),
      message: "chore: manual run from the UI",
      author: "Greg Rabago",
      email: "greg@sploro.eu",
      date: new Date().toISOString(),
    },
    provider: def.provider,
    trigger: "manual",
    status: "queued",
    jobs: runJobs(def, "pending").map((jb) => ({
      ...jb,
      started_at: null,
      finished_at: null,
      duration_seconds: null,
      steps: jb.steps.map((s) => ({ ...s, status: "pending" as const, duration_seconds: null })),
    })),
    workflow: body.workflow ?? null,
    created_at: new Date().toISOString(),
    started_at: null,
    finished_at: null,
    duration_seconds: null,
    error: null,
  };
  db.runs.unshift(run);
  db.logs.set(id, []);
  emitRun(run);
  setTimeout(() => simulate(run, Math.random() < 0.3 ? (run.jobs[1]?.id ?? null) : null), 1200);
  return run;
}

function stats() {
  const finished = db.runs.filter((r) => r.duration_seconds !== null);
  const ok = db.runs.filter((r) => r.status === "success").length;
  const done = db.runs.filter((r) => ["success", "failed"].includes(r.status)).length;
  return {
    total_runs: db.runs.length,
    success_rate: done ? ok / done : 0,
    avg_duration_seconds: finished.length
      ? finished.reduce((a, r) => a + (r.duration_seconds ?? 0), 0) / finished.length
      : null,
    running: db.runs.filter((r) => ["running", "preparing"].includes(r.status)).length,
    queued: db.runs.filter((r) => r.status === "queued").length,
    by_day: Array.from({ length: 14 }, (_, i) => {
      const d = new Date(Date.now() - (13 - i) * 86_400_000);
      return {
        date: d.toISOString().slice(0, 10),
        success: 3 + ((i * 7) % 9),
        failed: (i * 5) % 4,
      };
    }),
  };
}

function hash(text: string): number {
  let h = 7;
  for (const c of text) h = (h * 31 + c.charCodeAt(0)) % 100_003;
  return h;
}

/** Deterministic fake docker-stats samples for a run (a ramp with noise). */
function mockSamples(run: Run): ResourceSample[] {
  const seed = hash(run.id);
  const length = Math.max(8, Math.min(90, Math.round((run.duration_seconds ?? 60) / 2)));
  return Array.from({ length }, (_, i) => {
    const ramp = Math.sin((i / length) * Math.PI);
    const noise = Math.sin(i * 1.7 + seed) * 0.12;
    return {
      t: i * 2,
      cpu_percent: Math.max(2, Math.round((60 + (seed % 140)) * (ramp + noise) * 10) / 10),
      memory_bytes: Math.round((180 + (seed % 700)) * 1024 * 1024 * (0.35 + ramp * 0.65 + noise)),
      containers: ramp > 0.1 ? 1 + (seed % 3) : 0,
    };
  });
}

function mockSummary(run: Run): ResourceSummary {
  const s = mockSamples(run);
  return {
    peak_memory_bytes: Math.max(...s.map((x) => x.memory_bytes)),
    peak_cpu_percent: Math.max(...s.map((x) => x.cpu_percent)),
    avg_cpu_percent: s.reduce((a, x) => a + x.cpu_percent, 0) / s.length,
    peak_containers: Math.max(...s.map((x) => x.containers)),
    samples: s.length,
    scope: run.provider === "github" ? "run" : "engine",
  };
}

function mockDebug(): DebugInfo {
  const tick = Date.now() / 4000;
  const runs = db.runs
    .slice(0, 30)
    .map((r) => (r.duration_seconds ? { ...r, resources: mockSummary(r) } : r));
  const done = runs.filter((r) => r.duration_seconds != null);
  const durations = done.map((r) => r.duration_seconds ?? 0).sort((a, b) => a - b);
  const peaks = done.map((r) => r.resources?.peak_memory_bytes ?? 0);
  return {
    engine: {
      available: true,
      error: null,
      version: "27.3.1",
      name: "openpipe",
      os: "Alpine Linux",
      kernel: "6.12.0",
      storage_driver: "overlay2",
      root_dir: "/var/lib/docker",
      cpus: 8,
      memory_total_bytes: 8 * 1024 ** 3,
      containers: 3,
      containers_running: 2,
      images: 6,
    },
    disk: [
      { type: "Images", total: 6, active: 2, size_bytes: 4.2e9, reclaimable_bytes: 3.1e9 },
      { type: "Containers", total: 3, active: 2, size_bytes: 2.1e6, reclaimable_bytes: 1e5 },
      { type: "Local Volumes", total: 4, active: 1, size_bytes: 6.3e8, reclaimable_bytes: 4.9e8 },
      { type: "Build Cache", total: 0, active: 0, size_bytes: 0, reclaimable_bytes: 0 },
    ],
    containers: [0, 1].map((i) => ({
      id: `c0ffee00000${i}`,
      name: i === 0 ? "act-CI-build" : "act-CI-lint",
      cpu_percent: Math.round((40 + 30 * Math.sin(tick + i)) * 10) / 10,
      memory_bytes: Math.round((300 + 120 * Math.sin(tick * 0.7 + i)) * 1024 * 1024),
      memory_limit_bytes: 8 * 1024 ** 3,
      memory_percent: 4 + i,
      run_id: db.runs[0]?.id ?? null,
      image: "catthehacker/ubuntu:act-latest",
    })),
    host: {
      cpu_count: 8,
      load_avg: [1.2, 0.9, 0.7],
      process_rss_bytes: 118 * 1024 ** 2,
      process_peak_rss_bytes: 142 * 1024 ** 2,
      memory_total_bytes: 8 * 1024 ** 3,
      memory_available_bytes: 5 * 1024 ** 3,
      cgroup_memory_bytes: 1.4 * 1024 ** 3,
      cgroup_memory_limit_bytes: null,
    },
    runs,
    totals: {
      runs: done.length,
      avg_duration_seconds: durations.length
        ? durations.reduce((a, b) => a + b, 0) / durations.length
        : null,
      p95_duration_seconds: durations.length
        ? durations[Math.floor(durations.length * 0.95)]
        : null,
      avg_queue_seconds: 1.4,
      avg_peak_memory_bytes: peaks.length ? peaks.reduce((a, b) => a + b, 0) / peaks.length : null,
      max_peak_memory_bytes: peaks.length ? Math.max(...peaks) : null,
      max_peak_cpu_percent: 190,
    },
  };
}

async function handle(method: string, url: URL, body: Record<string, unknown>): Promise<Response> {
  await delay();
  const path = url.pathname.replace(/^\/api/, "");
  const q = url.searchParams;

  if (path === "/system")
    return json({
      version: "0.1.0-mock",
      docker: { available: true, mode: "dind", version: "27.3.1", error: null },
      tools: { git: "2.47.0", act: "0.2.74", gitlab_ci_local: "4.56.2" },
      workspace_dir: "/data/workspace",
      state_dir: "/data/state",
      local_roots: ["/projects"],
      paused: Boolean(db.values["runner.paused"]),
    });
  if (path === "/setup/status")
    return json({
      completed: Boolean(db.values["setup.completed"]),
      steps: {
        docker: true,
        git: Boolean(db.values["git.user_email"]),
        workspace: true,
        repositories: db.repos.length > 0,
      },
    });
  if (path === "/settings" && method === "GET") return json({ fields: settingsFields(db.values) });
  if (path === "/settings" && method === "PATCH") {
    for (const [k, v] of Object.entries(body)) {
      if (k === "docker.host") return err(409, "docker.host is locked by an environment variable");
      if (k === "runner.max_concurrent_runs" && Number(v) < 1)
        return err(422, "runner.max_concurrent_runs must be >= 1");
      db.values[k] = v;
    }
    return json({ fields: settingsFields(db.values) });
  }
  if (path === "/stats") return json(stats());
  if (path === "/debug") return json(mockDebug());
  if (path === "/repositories" && method === "GET") return json(db.repos);
  if (path === "/repositories" && method === "POST") {
    const name = String(body.name || body.url || body.path || "repo");
    const repo: Repository = {
      ...(structuredClone(repositories[0]) as Repository),
      ...(body as Partial<Repository>),
      id: name
        .toLowerCase()
        .replace(/[^a-z0-9]+/g, "-")
        .replace(/^-|-$/g, ""),
      name,
      created_at: new Date().toISOString(),
      updated_at: new Date().toISOString(),
      last_checked_at: null,
      heads: {},
    };
    db.repos.push(repo);
    return json(repo, 201);
  }
  const repoMatch = path.match(/^\/repositories\/([^/]+)(?:\/(\w+))?$/);
  if (repoMatch) {
    const m = repoMatch;
    const repo = db.repos.find((r) => r.id === decodeURIComponent(m[1]));
    if (!repo) return err(404, "Repository not found");
    const sub = m[2];
    if (!sub && method === "GET") return json(repo);
    if (!sub && method === "PATCH")
      return json(Object.assign(repo, body, { updated_at: new Date().toISOString() }));
    if (!sub && method === "DELETE") {
      db.repos = db.repos.filter((r) => r !== repo);
      return new Response(null, { status: 204 });
    }
    if (sub === "sync") {
      repo.last_checked_at = new Date().toISOString();
      return json({
        branches: ["main", "develop", "feat/live-logs", "release/1.0"],
        heads: repo.heads,
      });
    }
    if (sub === "branches")
      return json(
        ["main", "develop", "feat/live-logs", "release/1.0"].map((name, i) => ({
          name,
          sha: `${i}abc123`.padEnd(40, "0"),
          commit: {
            sha: `${i}abc123`.padEnd(40, "0"),
            short_sha: `${i}abc123`,
            message: "fix: edge case",
            author: "Maya Chen",
            email: "maya@example.com",
            date: new Date(Date.now() - i * 3.6e6).toISOString(),
          },
        })),
      );
    if (sub === "pipeline") return json(defFor(repo.id === "infra-gitlab" ? "gitlab" : "github"));
  }
  if (path === "/detect") {
    const target = String(body.url ?? body.path ?? "");
    if (!target) return err(422, "Provide a url or a path");
    if (target.includes("empty"))
      return err(404, "No pipeline definition found (.github/workflows or .gitlab-ci.yml)");
    return json(defFor(target.includes("gitlab") ? "gitlab" : "github"));
  }
  if (path === "/runs" && method === "GET") {
    let items = db.runs.filter(
      (r) =>
        (!q.get("repository_id") || r.repository_id === q.get("repository_id")) &&
        (!q.get("status") || r.status === q.get("status")),
    );
    const total = items.length;
    const off = Number(q.get("offset") ?? 0);
    items = items.slice(off, off + Number(q.get("limit") ?? 50));
    return json({ items, total });
  }
  if (path === "/runs" && method === "DELETE") {
    const doomed = db.runs.filter(
      (r) =>
        r.finished_at &&
        (!q.get("repository_id") || r.repository_id === q.get("repository_id")) &&
        (!q.get("status") || r.status === q.get("status")),
    );
    db.runs = db.runs.filter((r) => !doomed.includes(r));
    return json({ deleted: doomed.length });
  }
  if (path === "/runs" && method === "POST")
    return json(newRun(body as Record<string, string>), 202);
  const runMatch = path.match(/^\/runs\/([^/]+)(?:\/(\w+))?$/);
  if (runMatch) {
    const m = runMatch;
    const run = db.runs.find((r) => r.id === m[1]);
    if (!run) return err(404, "Run not found");
    const sub = m[2];
    if (!sub && method === "GET") return json(run);
    if (!sub && method === "DELETE") {
      db.runs = db.runs.filter((r) => r !== run);
      return new Response(null, { status: 204 });
    }
    if (sub === "resources")
      return json({ summary: mockSummary(run), samples: mockSamples(run), live: false });
    if (sub === "cancel") {
      run.status = "cancelled";
      run.finished_at = new Date().toISOString();
      for (const jb of run.jobs)
        if (jb.status === "running" || jb.status === "pending") jb.status = "cancelled";
      emitRun(run);
      for (const l of runListeners.get(run.id) ?? []) l("end", {});
      return json(run);
    }
    if (sub === "retry")
      return json(
        newRun({
          repository_id: run.repository_id ?? undefined,
          ref: run.source.ref ?? undefined,
          url: run.source.url ?? undefined,
          path: run.source.path ?? undefined,
        }),
        202,
      );
    if (sub === "logs") {
      const after = Number(q.get("after") ?? 0);
      const job = q.get("job");
      return json(logsFor(run).filter((l) => l.seq > after && (!job || l.job === job)));
    }
  }
  if (path === "/fs/browse") return json(browse(q.get("path") ?? undefined));
  return err(404, `No mock for ${method} ${path}`);
}

class FakeEventSource {
  static readonly CONNECTING = 0;
  static readonly OPEN = 1;
  static readonly CLOSED = 2;
  readyState = 0;
  onopen: (() => void) | null = null;
  onerror: (() => void) | null = null;
  private handlers = new Map<string, Set<(e: MessageEvent) => void>>();
  private off: () => void = () => {};
  constructor(url: string) {
    const m = url.match(/\/api\/runs\/([^/]+)\/events/);
    const listener: Listener = (event, data) => {
      for (const h of this.handlers.get(event) ?? [])
        h({ data: JSON.stringify(data) } as MessageEvent);
    };
    setTimeout(() => {
      if (this.readyState === 2) return;
      this.readyState = 1;
      this.onopen?.();
      if (m) {
        const set = runListeners.get(m[1]) ?? new Set();
        runListeners.set(m[1], set);
        set.add(listener);
        this.off = () => set.delete(listener);
      } else {
        globalListeners.add(listener);
        this.off = () => globalListeners.delete(listener);
      }
    }, 80);
  }
  addEventListener(name: string, fn: (e: MessageEvent) => void) {
    const set = this.handlers.get(name) ?? new Set();
    set.add(fn);
    this.handlers.set(name, set);
  }
  close() {
    this.readyState = 2;
    this.off();
  }
}

export function installMockApi(): void {
  const realFetch = window.fetch.bind(window);
  window.fetch = async (input: RequestInfo | URL, init?: RequestInit) => {
    const raw = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
    const url = new URL(raw, window.location.origin);
    if (!url.pathname.startsWith("/api/")) return realFetch(input, init);
    const body = init?.body ? (JSON.parse(String(init.body)) as Record<string, unknown>) : {};
    return handle((init?.method ?? "GET").toUpperCase(), url, body);
  };
  (window as unknown as { EventSource: unknown }).EventSource = FakeEventSource;
  // eslint-disable-next-line no-console
  console.info("[openpipe] mock API enabled");
  // Keep one live run going so the demo always has motion.
  const live = db.runs[0];
  live.jobs = runJobs(live.provider === "gitlab" ? gitlabPipeline : githubPipeline, "pending").map(
    (jb) => ({ ...jb, started_at: null, finished_at: null, duration_seconds: null }),
  );
  db.logs.set(live.id, []);
  setTimeout(() => simulate(live), 600);
}
