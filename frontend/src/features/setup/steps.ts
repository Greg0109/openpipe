export const STEP_IDS = [
  "welcome",
  "docker",
  "git",
  "cloud",
  "workspace",
  "repositories",
  "runner",
  "finish",
] as const;
export type StepId = (typeof STEP_IDS)[number];

export const STEP_LABELS: Record<StepId, string> = {
  welcome: "Welcome",
  docker: "Docker engine",
  git: "Git & GitHub",
  cloud: "Cloud logins",
  workspace: "Workspace",
  repositories: "Repositories",
  runner: "Runner",
  finish: "Finish",
};

/** Settings keys edited (and saved) on each step. */
export const STEP_KEYS: Partial<Record<StepId, string[]>> = {
  docker: ["docker.mode", "docker.host"],
  git: ["git.token", "git.user_name", "git.user_email", "git.clone_depth"],
  cloud: ["cloud.aws_profile", "cloud.aws_region", "cloud.gcp_account", "cloud.azure_subscription"],
  workspace: ["paths.workspace_dir", "paths.local_roots"],
  runner: ["runner.max_concurrent_runs", "runner.run_timeout_minutes", "runner.act_platform_image"],
};
