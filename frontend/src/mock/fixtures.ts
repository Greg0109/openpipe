/** Demo fixtures for the dev-only mock API (VITE_MOCK_API=1). Never bundled unless enabled. */
import type {
  FsListing,
  LogLine,
  PipelineDefinition,
  Repository,
  Run,
  RunJob,
  SettingsField,
} from "../api/types";

const ago = (s: number) => new Date(Date.now() - s * 1000).toISOString();

export const gitlabPipeline: PipelineDefinition = {
  provider: "gitlab",
  files: [".gitlab-ci.yml"],
  workflows: [],
  stages: ["build", "test", "package", "deploy"],
  warnings: ["Job `deploy:prod` uses `rules:` - evaluated as always for local runs"],
  jobs: [
    j("compile", "build", [], "rust:1.84", ["cargo build --release"]),
    j("lint", "build", [], "rust:1.84", ["cargo clippy -- -D warnings", "cargo fmt --check"]),
    j("unit", "test", [], "rust:1.84", ["cargo test --lib"]),
    j("integration", "test", ["compile"], "rust:1.84", [
      "docker compose up -d",
      "cargo test --test api",
    ]),
    j("coverage", "test", ["unit"], "rust:1.84", ["cargo llvm-cov"], true),
    j("docker-image", "package", [], "docker:27", ["docker build -t app ."]),
    j("deploy:staging", "deploy", [], "alpine:3", ["./scripts/deploy.sh staging"]),
    j("deploy:prod", "deploy", [], "alpine:3", ["./scripts/deploy.sh prod"], false, "manual"),
  ],
};

export const githubPipeline: PipelineDefinition = {
  provider: "github",
  files: [".github/workflows/ci.yml", ".github/workflows/release.yml"],
  workflows: [
    { name: "CI", file: "ci.yml", events: ["push", "pull_request"] },
    { name: "Release", file: "release.yml", events: ["push"] },
  ],
  stages: ["CI", "Release"],
  warnings: [],
  jobs: [
    j(
      "ci.yml/lint",
      "CI",
      [],
      "ubuntu-latest",
      ["actions/checkout@v4", "npm ci", "npm run lint"],
      false,
      null,
      "lint",
    ),
    j(
      "ci.yml/test",
      "CI",
      [],
      "ubuntu-latest",
      ["actions/checkout@v4", "npm ci", "npm test"],
      false,
      null,
      "test",
    ),
    j(
      "ci.yml/typecheck",
      "CI",
      [],
      "ubuntu-latest",
      ["actions/checkout@v4", "npm run typecheck"],
      false,
      null,
      "typecheck",
    ),
    j(
      "ci.yml/build",
      "CI",
      ["ci.yml/lint", "ci.yml/test", "ci.yml/typecheck"],
      "ubuntu-latest",
      ["npm run build"],
      false,
      null,
      "build",
    ),
    j(
      "release.yml/publish",
      "Release",
      [],
      "ubuntu-latest",
      ["npm publish"],
      false,
      "startsWith(github.ref, 'refs/tags/')",
      "publish",
    ),
  ],
};

function j(
  id: string,
  stage: string,
  needs: string[],
  image: string | null,
  steps: string[],
  allow_failure = false,
  when: string | null = null,
  name?: string,
) {
  return { id, name: name ?? id, stage, needs, image, steps, allow_failure, when };
}

export const repositories: Repository[] = [
  repo(
    "acme-api",
    "acme/api",
    "https://github.com/acme/api.git",
    null,
    ["main", "release/*"],
    "branches",
    [],
  ),
  repo("acme-web", "acme/web", "https://github.com/acme/web.git", null, ["*"], "commits", [
    "greg@sploro.eu",
  ]),
  repo(
    "infra-gitlab",
    "platform/infra",
    "https://gitlab.com/platform/infra.git",
    null,
    ["main"],
    "branches",
    [],
  ),
  repo("scratch", "scratch", null, "/projects/scratch", ["main"], "branches", [], false),
];

function repo(
  id: string,
  name: string,
  url: string | null,
  path: string | null,
  branches: string[],
  follow_mode: "branches" | "commits",
  follow_authors: string[],
  auto_run = true,
): Repository {
  return {
    id,
    name,
    kind: url ? "git" : "local",
    url,
    path,
    branches,
    follow_mode,
    follow_authors,
    auto_run,
    workflows: [],
    event: "push",
    env: id === "acme-api" ? { RUST_LOG: "info", DATABASE_URL: "postgres://postgres@db/test" } : {},
    env_commands: [],
    skip_actions: [],
    registries: [],
    created_at: ago(86400 * 30),
    updated_at: ago(3600),
    last_checked_at: ago(42),
    heads: { main: `9f3c2ab${"0".repeat(33)}` },
  };
}

export function runJobs(def: PipelineDefinition, status: RunJob["status"] = "success"): RunJob[] {
  return def.jobs.map((job) => ({
    id: job.id,
    name: job.name,
    stage: job.stage,
    needs: job.needs,
    status,
    started_at: status === "pending" ? null : ago(300),
    finished_at: status === "success" || status === "failed" ? ago(240) : null,
    duration_seconds:
      status === "success" || status === "failed" ? 20 + ((job.id.length * 7) % 90) : null,
    steps: job.steps.map((name) => ({
      name,
      status,
      duration_seconds: status === "pending" ? null : 6 + (name.length % 20),
    })),
  }));
}

const authors = ["Greg Rabago", "Maya Chen", "Tomas Ruiz", "Ines Duarte"];
const messages = [
  "fix: handle empty workflow file in detector",
  "feat: stream job logs over SSE",
  "chore: bump dependencies",
  "refactor: split run manager from queue",
  "test: cover watcher branch filter",
  "docs: explain DinD privileged mode",
  "fix(ui): keep scroll position when logs append",
  "perf: cache git ls-remote for 30s",
];

export function makeRuns(): Run[] {
  const runs: Run[] = [];
  const statuses: Run["status"][] = [
    "running",
    "queued",
    "success",
    "success",
    "failed",
    "success",
    "success",
    "cancelled",
    "success",
    "failed",
    "success",
    "success",
    "success",
    "error",
    "success",
    "success",
  ];
  statuses.forEach((status, i) => {
    const r = repositories[i % 3];
    const def = r.id === "infra-gitlab" ? gitlabPipeline : githubPipeline;
    const age = i === 0 ? 70 : i * 5400 + 600;
    const finished = !["running", "queued", "preparing"].includes(status);
    const duration = finished ? 40 + ((i * 53) % 400) : null;
    let jobs = runJobs(def, finished ? (status === "failed" ? "success" : "success") : "pending");
    if (status === "failed") {
      jobs = jobs.map((jb, k) =>
        k === Math.floor(jobs.length / 2)
          ? { ...jb, status: "failed" as const }
          : k > jobs.length / 2
            ? { ...jb, status: "skipped" as const }
            : jb,
      );
    }
    if (status === "cancelled")
      jobs = jobs.map((jb, k) => (k > 2 ? { ...jb, status: "cancelled" as const } : jb));
    const sha = `${(i + 1).toString(16).padStart(2, "0")}e4c1a7b9d03f5128a6c4d7e9b1f20a3c58d6e7f`;
    runs.push({
      id: `run${(i + 1).toString().padStart(4, "0")}${"a".repeat(24)}`,
      number: 120 - i,
      repository_id: r.id,
      source: {
        kind: r.kind,
        url: r.url,
        path: r.path,
        ref: i % 4 === 0 ? "main" : i % 4 === 1 ? "feat/live-logs" : "main",
      },
      commit: {
        sha,
        short_sha: sha.slice(0, 7),
        message: messages[i % messages.length],
        author: authors[i % authors.length],
        email: "dev@example.com",
        date: ago(age + 30),
      },
      provider: def.provider,
      trigger: (["watcher", "manual", "watcher", "cli", "api"] as const)[i % 5],
      status,
      jobs,
      workflow: null,
      created_at: ago(age),
      started_at: status === "queued" ? null : ago(age - 2),
      finished_at: finished ? ago(age - (duration ?? 0)) : null,
      duration_seconds: duration,
      error: status === "error" ? "act exited with code 137 (out of memory)" : null,
    });
  });
  // a heavy finished run for virtualization demos
  runs[2] = {
    ...runs[2],
    id: "heavy0000000000000000000000000000",
    source: { ...runs[2].source, ref: "perf/huge-logs" },
  };
  return runs;
}

const lorem = [
  "Compiling serde v1.0.219",
  "Compiling tokio v1.44.2",
  "Downloading crates ...",
  "Running unittests src/lib.rs",
  "test detector::parses_empty ... ok",
  "test queue::respects_concurrency ... ok",
  "resolving dependencies",
  "fetching https://registry.npmjs.org/react",
  "cache hit: node_modules (412 MB)",
  "writing dist/assets/index-4f1a2c.js 182.4 kB",
];

export function generateLogs(runId: string, jobs: RunJob[], count: number): LogLine[] {
  const lines: LogLine[] = [];
  let seq = 1;
  const t0 = Date.now() - 600_000;
  const push = (job: string | null, stream: LogLine["stream"], text: string) =>
    lines.push({ seq: seq++, ts: new Date(t0 + seq * 40).toISOString(), job, stream, text });
  push(null, "system", `Run ${runId.slice(0, 8)} prepared - checking out commit`);
  const per = Math.max(8, Math.floor(count / Math.max(1, jobs.length)));
  for (const job of jobs) {
    if (job.status === "pending" || job.status === "skipped") continue;
    push(job.id, "system", `[${job.name}] job started`);
    for (const step of job.steps.length ? job.steps : [{ name: "run" }]) {
      push(job.id, "stdout", `::group::\u001b[1m${step.name}\u001b[0m`);
      const n = Math.max(3, Math.floor(per / Math.max(1, job.steps.length || 1)));
      for (let k = 0; k < n; k++) {
        const base = lorem[(k + seq) % lorem.length];
        const color =
          k % 7 === 0
            ? "\u001b[32m"
            : k % 11 === 0
              ? "\u001b[33mwarning:\u001b[0m "
              : k % 13 === 0
                ? "\u001b[36m"
                : "";
        push(
          job.id,
          "stdout",
          `${color}${base}${color.endsWith("m") && color.startsWith("\u001b[3") && !color.includes("warning") ? "\u001b[0m" : ""} #${k}`,
        );
      }
      if (job.status === "failed" && step === job.steps[job.steps.length - 1]) {
        push(job.id, "stderr", "\u001b[1;31merror[E0308]\u001b[0m: mismatched types");
        push(job.id, "stderr", "\u001b[34m  --> \u001b[0msrc/runs/manager.rs:212:18");
        push(job.id, "stderr", "\u001b[31mProcess completed with exit code 101.\u001b[0m");
      }
      push(job.id, "stdout", "::endgroup::");
    }
    push(
      job.id,
      "system",
      `[${job.name}] ${job.status === "failed" ? "\u001b[31mfailed" : "\u001b[32msucceeded"}\u001b[0m`,
    );
  }
  return lines;
}

export function settingsFields(values: Record<string, unknown>): SettingsField[] {
  const f = (
    key: string,
    group: string,
    label: string,
    description: string,
    type: SettingsField["type"],
    def: unknown,
    extra: Partial<SettingsField> = {},
  ): SettingsField => ({
    key,
    group,
    label,
    description,
    type,
    default: def,
    value: key in values ? values[key] : def,
    locked: false,
    ...extra,
  });
  return [
    f(
      "docker.mode",
      "Docker",
      "Engine mode",
      "dind starts dockerd inside the container (privileged); socket uses the host socket.",
      "select",
      "auto",
      { options: ["auto", "dind", "socket"], restart_required: true },
    ),
    f(
      "docker.host",
      "Docker",
      "Docker host",
      "Optional DOCKER_HOST override, e.g. unix:///var/run/docker.sock.",
      "string",
      "",
      { locked: true, value: "unix:///var/run/docker.sock" },
    ),
    f(
      "runner.max_concurrent_runs",
      "Runner",
      "Concurrent runs",
      "How many pipelines may run at the same time.",
      "int",
      2,
      { min: 1, max: 16, unit: "runs" },
    ),
    f(
      "runner.run_timeout_minutes",
      "Runner",
      "Run timeout",
      "A run is cancelled after this long.",
      "int",
      60,
      { min: 1, max: 1440, unit: "min" },
    ),
    f(
      "runner.retries",
      "Runner",
      "Automatic retries",
      "Rerun a run that ended failed or error up to this many times. Cancelled and timed-out runs are never retried. 0 = off.",
      "int",
      0,
      { min: 0, max: 10, unit: "retries" },
    ),
    f(
      "runner.retry_delay_seconds",
      "Runner",
      "Retry delay",
      "Wait before each automatic retry.",
      "int",
      5,
      { min: 0, max: 3600, unit: "s" },
    ),
    f(
      "runner.keep_runs",
      "Runner",
      "Runs to keep",
      "Older runs and their logs are pruned.",
      "int",
      200,
      { min: 10, max: 10000, unit: "runs" },
    ),
    f(
      "runner.act_platform_image",
      "Runner",
      "act platform image",
      "Image used for ubuntu-latest (act -P).",
      "string",
      "catthehacker/ubuntu:act-latest",
    ),
    f(
      "runner.act_extra_args",
      "Runner",
      "act extra arguments",
      "Appended to every act invocation.",
      "list",
      [],
    ),
    f(
      "git.token",
      "Git",
      "GitHub token",
      "Needed for private repositories. Stored masked.",
      "password",
      "",
      { is_set: Boolean(values["git.token"]) },
    ),
    f(
      "git.user_name",
      "Git",
      "Commit author name",
      "Identity used by pipelines that commit.",
      "string",
      "OpenPipe",
    ),
    f("git.user_email", "Git", "Commit author email", "", "string", "openpipe@localhost"),
    f("git.clone_depth", "Git", "Clone depth", "Shallow clone depth (0 = full).", "int", 50, {
      min: 0,
      max: 100000,
      unit: "commits",
    }),
    f(
      "cloud.aws_profile",
      "Cloud",
      "AWS profile",
      "AWS CLI profile (e.g. SSO) for registry logins.",
      "string",
      "",
    ),
    f("cloud.aws_region", "Cloud", "AWS region", "Default region for AWS logins.", "string", ""),
    f("cloud.gcp_account", "Cloud", "Google Cloud account", "gcloud account.", "string", ""),
    f(
      "cloud.azure_subscription",
      "Cloud",
      "Azure subscription",
      "Subscription id or name.",
      "string",
      "",
    ),
    f(
      "watcher.enabled",
      "Watcher",
      "Watch followed repositories",
      "Poll remotes and trigger runs on new commits.",
      "bool",
      true,
    ),
    f("watcher.interval_seconds", "Watcher", "Poll interval", "", "int", 60, {
      min: 10,
      max: 3600,
      unit: "s",
    }),
    f(
      "paths.workspace_dir",
      "Paths",
      "Workspace directory",
      "Git checkouts live here.",
      "string",
      "/data/workspace",
      { restart_required: true },
    ),
    f(
      "paths.local_roots",
      "Paths",
      "Local roots",
      "Local repositories must live under one of these.",
      "list",
      ["/projects"],
    ),
    f("setup.completed", "Interface", "Setup completed", "", "bool", false),
  ];
}

export function browse(path: string | undefined): FsListing {
  const p = path || "/projects";
  const tree: Record<string, string[]> = {
    "/projects": ["scratch", "acme-api", "acme-web", "notes", "dotfiles"],
    "/projects/scratch": [".github", "src"],
    "/projects/acme-api": ["src", "tests", "docs"],
  };
  const names = tree[p] ?? ["src", "docs"];
  return {
    path: p,
    parent: p === "/projects" ? null : p.split("/").slice(0, -1).join("/") || "/projects",
    entries: names.map((name) => ({
      name,
      path: `${p}/${name}`,
      is_dir: true,
      has_pipeline: ["scratch", "acme-api", "acme-web"].includes(name),
    })),
  };
}
