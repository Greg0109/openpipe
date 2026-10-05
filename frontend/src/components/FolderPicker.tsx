import { useQuery } from "@tanstack/react-query";
import { ArrowUp, ChevronRight, Folder, FolderGit2 } from "lucide-react";
import { useState } from "react";
import { api } from "../api/endpoints";
import { Button, ErrorState, Skeleton } from "./ui";

export function FolderPicker({
  value,
  onPick,
}: {
  value?: string | null;
  onPick: (path: string) => void;
}) {
  const [path, setPath] = useState<string | undefined>(value || undefined);
  const q = useQuery({ queryKey: ["browse", path ?? ""], queryFn: () => api.browse(path) });
  const crumbs = (q.data?.path ?? "").split("/").filter(Boolean);

  return (
    <div className="folder-picker">
      <div className="fp-bar">
        <button
          type="button"
          className="icon-btn"
          aria-label="Parent folder"
          disabled={!q.data?.parent}
          onClick={() => q.data?.parent && setPath(q.data.parent)}
        >
          <ArrowUp size={15} />
        </button>
        <nav className="fp-crumbs" aria-label="Current folder">
          {crumbs.length === 0 && <span className="muted">/</span>}
          {crumbs.map((c, i) => (
            <span key={`${c}-${i}`} className="fp-crumb">
              {i > 0 && <ChevronRight size={12} aria-hidden />}
              <button type="button" onClick={() => setPath(`/${crumbs.slice(0, i + 1).join("/")}`)}>
                {c}
              </button>
            </span>
          ))}
        </nav>
        <Button
          size="sm"
          variant="primary"
          disabled={!q.data}
          onClick={() => q.data && onPick(q.data.path)}
        >
          Select this folder
        </Button>
      </div>
      <div className="fp-list">
        {q.isLoading && (
          <>
            <Skeleton height={34} />
            <Skeleton height={34} />
            <Skeleton height={34} />
          </>
        )}
        {q.error && (
          <ErrorState
            error={q.error}
            onRetry={() => q.refetch()}
            title="Cannot browse this folder"
          />
        )}
        {q.data?.entries.filter((e) => e.is_dir).length === 0 && (
          <div className="muted fp-empty">No sub-folders</div>
        )}
        {q.data?.entries
          .filter((e) => e.is_dir)
          .map((e) => (
            <div key={e.path} className="fp-row" data-selected={value === e.path}>
              <button
                type="button"
                className="fp-open"
                onDoubleClick={() => setPath(e.path)}
                onClick={() => setPath(e.path)}
              >
                {e.has_pipeline ? (
                  <FolderGit2 size={16} className="accent" />
                ) : (
                  <Folder size={16} />
                )}
                <span>{e.name}</span>
                {e.has_pipeline && <span className="badge badge-ok">pipeline</span>}
              </button>
              <Button size="sm" variant="ghost" onClick={() => onPick(e.path)}>
                Choose
              </Button>
            </div>
          ))}
      </div>
    </div>
  );
}
