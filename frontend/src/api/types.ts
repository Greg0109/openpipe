// Domain types. Mirror of docs/references/design/architecture.md section 3 and 4.

export type Provider = "github" | "gitlab";
export type SourceKind = "git" | "local";
export type RunStatus =
  | "queued"
  | "preparing"
  | "running"
  | "success"
  | "failed"
  | "skipped"
  | "cancelled"
  | "error";
export type JobStatus = "pending" | "running" | "success" | "failed" | "skipped" | "cancelled";
export type FollowMode = "branches" | "commits";
export type Trigger = "manual" | "watcher" | "api" | "cli";

export type RegistryProvider = "aws-codeartifact" | "gcp-artifact-registry" | "azure-artifacts";

export interface RegistryLogin {
  provider: RegistryProvider;
  variable: string;
  profile: string;
  region: string;
  domain: string;
  domain_owner: string;
  export_credentials: boolean;
}

export interface Repository {
  id: string;
  name: string;
  kind: SourceKind;
  url: string | null;
  path: string | null;
  branches: string[];
  follow_mode: FollowMode;
  follow_authors: string[];
  auto_run: boolean;
  workflows: string[];
  event: string;
  env: Record<string, string>;
  env_commands: string[];
  registries: RegistryLogin[];
  skip_actions: string[];
  created_at: string;
  updated_at: string;
  last_checked_at: string | null;
  heads: Record<string, string>;
}

export type RepositoryCreate = Omit<
  Repository,
  "id" | "created_at" | "updated_at" | "last_checked_at" | "heads"
> & { id?: string };

export interface PipelineJob {
  id: string;
  name: string;
  stage: string;
  needs: string[];
  image: string | null;
  steps: string[];
  allow_failure: boolean;
  when: string | null;
}

export interface PipelineDefinition {
  provider: Provider;
  files: string[];
  workflows: { name: string; file: string; events: string[] }[];
  stages: string[];
  jobs: PipelineJob[];
  warnings: string[];
}

export interface CommitInfo {
  sha: string;
  short_sha: string;
  message: string;
  author: string;
  email: string;
  date: string;
}

export interface RunStep {
  name: string;
  status: JobStatus;
  duration_seconds: number | null;
}

export interface RunJob {
  id: string;
  name: string;
  stage: string;
  needs: string[];
  status: JobStatus;
  started_at: string | null;
  finished_at: string | null;
  duration_seconds: number | null;
  steps: RunStep[];
}

export interface Run {
  id: string;
  number: number;
  repository_id: string | null;
  source: {
    kind: SourceKind;
    url: string | null;
    path: string | null;
    upload?: string | null;
    label?: string | null;
    ref: string | null;
    branch?: string | null;
  };
  commit: CommitInfo | null;
  provider: Provider;
  trigger: Trigger;
  status: RunStatus;
  jobs: RunJob[];
  workflow: string | null;
  /** The chosen job(s) ran without the jobs they need. */
  no_deps?: boolean;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  duration_seconds: number | null;
  error: string | null;
  attempt?: number;
  resources?: ResourceSummary | null;
}

export interface LogLine {
  seq: number;
  ts: string;
  job: string | null;
  stream: "stdout" | "stderr" | "system";
  text: string;
}

export interface SystemInfo {
  version: string;
  docker: { available: boolean; mode: string; version: string | null; error: string | null };
  tools: { git: string | null; act: string | null; gitlab_ci_local: string | null };
  workspace_dir: string;
  state_dir: string;
  local_roots: string[];
  paused: boolean;
  host?: {
    hostname: string;
    platform: string;
    cpu_count: number;
    memory_total_bytes: number | null;
    memory_available_bytes: number | null;
    load_average: number[] | null;
  } | null;
  load?: { running: number; queued: number; max_concurrent_runs: number } | null;
  aws_token_state: "ok" | "needs_login" | "unknown";
}

export interface SetupStatus {
  completed: boolean;
  steps: { docker: boolean; git: boolean; workspace: boolean; repositories: boolean };
}

export interface SettingsField {
  key: string;
  group: string;
  label: string;
  description: string;
  type: "string" | "int" | "bool" | "select" | "password" | "list" | "map";
  value: unknown;
  default: unknown;
  options?: string[];
  min?: number;
  max?: number;
  unit?: string;
  locked: boolean;
  is_set?: boolean;
  restart_required?: boolean;
}

export type AwsLoginState = "idle" | "running" | "ok" | "failed" | "cancelled" | "timed_out";

export interface AwsLoginStatus {
  state: AwsLoginState;
  profile: string;
  url?: string | null;
  code?: string | null;
}

export interface Stats {
  total_runs: number;
  success_rate: number;
  avg_duration_seconds: number | null;
  running: number;
  queued: number;
  by_day: { date: string; success: number; failed: number }[];
}

export interface FsEntry {
  name: string;
  path: string;
  is_dir: boolean;
  has_pipeline: boolean;
}

export interface FsListing {
  path: string;
  parent: string | null;
  entries: FsEntry[];
}

export interface BranchInfo {
  name: string;
  sha: string;
  commit: CommitInfo;
}

export interface RunFilters {
  repository_id?: string;
  status?: string;
  limit?: number;
  offset?: number;
}

export interface RunRequest {
  repository_id?: string;
  url?: string;
  path?: string;
  ref?: string;
  workflow?: string;
  job?: string;
  /** Run `job` (or the GitLab job in `workflow`) without the jobs it needs. */
  no_deps?: boolean;
  event?: string;
}

export interface ResourceSample {
  t: number;
  cpu_percent: number;
  memory_bytes: number;
  containers: number;
}

export interface ResourceSummary {
  peak_memory_bytes: number;
  peak_cpu_percent: number;
  avg_cpu_percent: number;
  peak_containers: number;
  samples: number;
  /** `run`: only the run's own containers; `engine`: everything on the Docker engine. */
  scope: "run" | "engine";
}

export interface RunResources {
  summary: ResourceSummary | null;
  samples: ResourceSample[];
  live: boolean;
}

export interface ContainerStat {
  id: string;
  name: string;
  cpu_percent: number;
  memory_bytes: number;
  memory_limit_bytes: number;
  memory_percent: number;
  run_id: string | null;
  image: string;
}

export interface EngineInfo {
  available: boolean;
  error: string | null;
  version: string | null;
  name: string | null;
  os: string | null;
  kernel: string | null;
  storage_driver: string | null;
  root_dir: string | null;
  cpus: number;
  memory_total_bytes: number;
  containers: number;
  containers_running: number;
  images: number;
}

export interface DiskUsage {
  type: string;
  total: number;
  active: number;
  size_bytes: number;
  reclaimable_bytes: number;
}

export interface HostStats {
  cpu_count: number;
  load_avg: number[];
  process_rss_bytes: number | null;
  process_peak_rss_bytes: number | null;
  memory_total_bytes: number | null;
  memory_available_bytes: number | null;
  cgroup_memory_bytes: number | null;
  cgroup_memory_limit_bytes: number | null;
}

export interface RunTotals {
  runs: number;
  avg_duration_seconds: number | null;
  p95_duration_seconds: number | null;
  avg_queue_seconds: number | null;
  avg_peak_memory_bytes: number | null;
  max_peak_memory_bytes: number | null;
  max_peak_cpu_percent: number | null;
}

export interface DebugInfo {
  engine: EngineInfo;
  disk: DiskUsage[];
  containers: ContainerStat[];
  host: HostStats;
  runs: Run[];
  totals: RunTotals;
}

/** Per-job step edits for one run (GitHub workflows): `POST /api/runs` `step_plans`. */
export interface StepPlan {
  job: string;
  skip?: string[];
  commands?: Record<string, string>;
}
