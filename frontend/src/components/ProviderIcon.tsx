import { Folder, GitBranch } from "lucide-react";
import type { Repository } from "../api/types";
import { providerFromUrl } from "../lib/format";

export function GithubMark({ size = 16 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 16 16" fill="currentColor" aria-hidden>
      <path d="M8 0C3.58 0 0 3.58 0 8c0 3.54 2.29 6.53 5.47 7.59.4.07.55-.17.55-.38 0-.19-.01-.82-.01-1.49-2.01.37-2.53-.49-2.69-.94-.09-.23-.48-.94-.82-1.13-.28-.15-.68-.52-.01-.53.63-.01 1.08.58 1.23.82.72 1.21 1.87.87 2.33.66.07-.52.28-.87.51-1.07-1.78-.2-3.64-.89-3.64-3.95 0-.87.31-1.59.82-2.15-.08-.2-.36-1.02.08-2.12 0 0 .67-.21 2.2.82a7.6 7.6 0 0 1 4 0c1.53-1.04 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82 1.27.82 2.15 0 3.07-1.87 3.75-3.65 3.95.29.25.54.73.54 1.48 0 1.07-.01 1.93-.01 2.2 0 .21.15.46.55.38A8.01 8.01 0 0 0 16 8c0-4.42-3.58-8-8-8Z" />
    </svg>
  );
}

export function GitlabMark({ size = 16 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 16 16" fill="currentColor" aria-hidden>
      <path d="m15.7 6.2-.02-.04-2.2-5.75a.58.58 0 0 0-1.1.05l-1.48 4.54H5.1L3.62.46a.58.58 0 0 0-1.1-.05L.32 6.16l-.02.04a4.1 4.1 0 0 0 1.36 4.74l.01.01.03.02 3.37 2.52 1.67 1.26 1.01.77a.68.68 0 0 0 .82 0l1.01-.77 1.67-1.26 3.4-2.55.01-.01a4.1 4.1 0 0 0 1.35-4.73Z" />
    </svg>
  );
}

export function ProviderIcon({
  repo,
  size = 16,
}: {
  repo: Pick<Repository, "kind" | "url">;
  size?: number;
}) {
  if (repo.kind === "local") return <Folder size={size} aria-label="Local folder" />;
  const p = providerFromUrl(repo.url);
  if (p === "github") return <GithubMark size={size} />;
  if (p === "gitlab") return <GitlabMark size={size} />;
  return <GitBranch size={size} aria-label="Git" />;
}
