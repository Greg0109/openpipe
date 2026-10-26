import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api/endpoints";
import type { Repository, RepositoryCreate, RunFilters, RunRequest } from "../api/types";
import { isActive } from "../lib/status";

export const useSystem = () =>
  useQuery({ queryKey: ["system"], queryFn: api.system, refetchInterval: 15_000 });
export const useSetupStatus = () => useQuery({ queryKey: ["setup"], queryFn: api.setupStatus });
export const useSettings = () => useQuery({ queryKey: ["settings"], queryFn: api.settings });
export const useStats = () => useQuery({ queryKey: ["stats"], queryFn: api.stats });
export const useRepositories = () => useQuery({ queryKey: ["repos"], queryFn: api.repositories });
export const useRepository = (id: string) =>
  useQuery({ queryKey: ["repo", id], queryFn: () => api.repository(id) });
export const useBranches = (id: string, enabled = true) =>
  useQuery({ queryKey: ["branches", id], queryFn: () => api.branches(id), enabled });
export const usePipeline = (id: string, ref?: string) =>
  useQuery({
    queryKey: ["pipeline", id, ref ?? ""],
    queryFn: () => api.repositoryPipeline(id, ref),
    enabled: !!id,
    retry: false,
  });
export const useRuns = (filters: RunFilters = {}) =>
  useQuery({
    queryKey: ["runs", filters],
    queryFn: () => api.runs(filters),
    placeholderData: (prev) => prev,
  });
export const useRun = (id: string) =>
  useQuery({
    queryKey: ["run", id],
    queryFn: () => api.run(id),
    refetchInterval: (q) => (q.state.data && isActive(q.state.data.status) ? 5000 : false),
  });

export const useDebug = () =>
  useQuery({ queryKey: ["debug"], queryFn: api.debug, refetchInterval: 5000 });
export const useRunResources = (id: string, active: boolean) =>
  useQuery({
    queryKey: ["run-resources", id],
    queryFn: () => api.runResources(id),
    refetchInterval: active ? 3000 : false,
  });

export function useAwsLoginMutations() {
  return {
    start: useMutation({ mutationFn: (profile: string) => api.startAwsLogin(profile) }),
    cancel: useMutation({ mutationFn: () => api.cancelAwsLogin() }),
  };
}

export function useSaveSettings() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: api.saveSettings,
    onSuccess: (data) => {
      qc.setQueryData(["settings"], data);
      qc.invalidateQueries({ queryKey: ["setup"] });
      qc.invalidateQueries({ queryKey: ["system"] });
    },
  });
}

export function useRepoMutations() {
  const qc = useQueryClient();
  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["repos"] });
    qc.invalidateQueries({ queryKey: ["setup"] });
  };
  return {
    create: useMutation({
      mutationFn: (b: Partial<RepositoryCreate>) => api.createRepository(b),
      onSuccess: refresh,
    }),
    update: useMutation({
      mutationFn: ({ id, body }: { id: string; body: Partial<RepositoryCreate> }) =>
        api.updateRepository(id, body),
      onSuccess: (repo: Repository) => {
        qc.setQueryData(["repo", repo.id], repo);
        refresh();
      },
    }),
    remove: useMutation({
      mutationFn: (id: string) => api.deleteRepository(id),
      onSuccess: refresh,
    }),
    sync: useMutation({
      mutationFn: (id: string) => api.syncRepository(id),
      onSuccess: (_d, id) => {
        qc.invalidateQueries({ queryKey: ["repo", id] });
        qc.invalidateQueries({ queryKey: ["branches", id] });
        refresh();
      },
    }),
  };
}

export function useRunMutations() {
  const qc = useQueryClient();
  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["runs"] });
    qc.invalidateQueries({ queryKey: ["stats"] });
  };
  return {
    create: useMutation({ mutationFn: (b: RunRequest) => api.createRun(b), onSuccess: refresh }),
    cancel: useMutation({
      mutationFn: (id: string) => api.cancelRun(id),
      onSuccess: (run) => {
        qc.setQueryData(["run", run.id], run);
        refresh();
      },
    }),
    retry: useMutation({ mutationFn: (id: string) => api.retryRun(id), onSuccess: refresh }),
    retryJobs: useMutation({
      mutationFn: (v: { id: string; jobs?: string[]; failed_only?: boolean; no_deps?: boolean }) =>
        api.retryJobs(v.id, { jobs: v.jobs, failed_only: v.failed_only, no_deps: v.no_deps }),
      onSuccess: refresh,
    }),
    remove: useMutation({ mutationFn: (id: string) => api.deleteRun(id), onSuccess: refresh }),
    clear: useMutation({
      mutationFn: (filters: { repository_id?: string; status?: string }) => api.clearRuns(filters),
      onSuccess: refresh,
    }),
  };
}
