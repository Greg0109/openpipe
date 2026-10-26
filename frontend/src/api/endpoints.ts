import { del, get, patch, post } from "./client";
import type {
  AwsLoginStatus,
  BranchInfo,
  DebugInfo,
  FsListing,
  LogLine,
  PipelineDefinition,
  Repository,
  RepositoryCreate,
  Run,
  RunFilters,
  RunRequest,
  RunResources,
  SettingsField,
  SetupStatus,
  Stats,
  SystemInfo,
} from "./types";

export const api = {
  system: () => get<SystemInfo>("/system"),
  setupStatus: () => get<SetupStatus>("/setup/status"),
  settings: () => get<{ fields: SettingsField[] }>("/settings"),
  saveSettings: (values: Record<string, unknown>) =>
    patch<{ fields: SettingsField[] }>("/settings", values),
  stats: () => get<Stats>("/stats"),
  debug: () => get<DebugInfo>("/debug"),

  awsLoginStatus: () => get<AwsLoginStatus>("/settings/aws-login"),
  startAwsLogin: (profile = "") => post<AwsLoginStatus>("/settings/aws-login/start", { profile }),
  cancelAwsLogin: () => post<AwsLoginStatus>("/settings/aws-login/cancel"),

  repositories: () => get<Repository[]>("/repositories"),
  repository: (id: string) => get<Repository>(`/repositories/${encodeURIComponent(id)}`),
  createRepository: (body: Partial<RepositoryCreate>) => post<Repository>("/repositories", body),
  updateRepository: (id: string, body: Partial<RepositoryCreate>) =>
    patch<Repository>(`/repositories/${encodeURIComponent(id)}`, body),
  deleteRepository: (id: string) => del(`/repositories/${encodeURIComponent(id)}`),
  syncRepository: (id: string) =>
    post<{ branches: string[]; heads: Record<string, string> }>(
      `/repositories/${encodeURIComponent(id)}/sync`,
    ),
  branches: (id: string) => get<BranchInfo[]>(`/repositories/${encodeURIComponent(id)}/branches`),
  repositoryPipeline: (id: string, ref?: string) =>
    get<PipelineDefinition>(`/repositories/${encodeURIComponent(id)}/pipeline`, { ref }),
  detect: (body: { url?: string; path?: string; ref?: string }) =>
    post<PipelineDefinition>("/detect", body),

  runs: (filters: RunFilters = {}) =>
    get<{ items: Run[]; total: number }>("/runs", {
      repository_id: filters.repository_id,
      status: filters.status,
      limit: filters.limit ?? 50,
      offset: filters.offset ?? 0,
    }),
  createRun: (body: RunRequest) => post<Run>("/runs", body),
  run: (id: string) => get<Run>(`/runs/${id}`),
  cancelRun: (id: string) => post<Run>(`/runs/${id}/cancel`),
  retryRun: (id: string) => post<Run>(`/runs/${id}/retry`),
  retryJobs: (id: string, body: { jobs?: string[]; failed_only?: boolean; no_deps?: boolean }) =>
    post<Run>(`/runs/${id}/retry`, body),
  deleteRun: (id: string) => del(`/runs/${id}`),
  clearRuns: (filters: { repository_id?: string; status?: string } = {}) =>
    del<{ deleted: number }>("/runs", filters),
  runLogs: (id: string, query: { job?: string; after?: number } = {}) =>
    get<LogLine[]>(`/runs/${id}/logs`, query),

  runResources: (id: string) => get<RunResources>(`/runs/${id}/resources`),

  browse: (path?: string) => get<FsListing>("/fs/browse", { path }),
};
