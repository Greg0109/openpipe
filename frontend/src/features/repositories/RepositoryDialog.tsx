import { useState } from "react";
import type { Repository } from "../../api/types";
import { RepositoryForm } from "../../components/RepositoryForm";
import { Dialog, useToast } from "../../components/ui";
import { useRepoMutations } from "../../hooks/queries";

export function RepositoryDialog({
  open,
  repo,
  onClose,
  onSaved,
}: {
  open: boolean;
  repo?: Repository;
  onClose: () => void;
  onSaved?: (r: Repository) => void;
}) {
  const { create, update } = useRepoMutations();
  const toast = useToast();
  const [error, setError] = useState<string | null>(null);
  const busy = create.isPending || update.isPending;
  return (
    <Dialog
      open={open}
      onClose={onClose}
      title={repo ? `Edit ${repo.name}` : "Add repository"}
      description={repo ? undefined : "Follow a Git repository or a local folder."}
      size="lg"
    >
      <RepositoryForm
        key={repo?.id ?? "new"}
        initial={repo}
        busy={busy}
        error={error}
        submitLabel={repo ? "Save changes" : "Add repository"}
        onCancel={onClose}
        onSubmit={(values) => {
          setError(null);
          const done = (r: Repository) => {
            toast(repo ? "Repository updated" : `Added ${r.name}`, "success");
            onSaved?.(r);
            onClose();
          };
          if (repo)
            update.mutate(
              { id: repo.id, body: values },
              { onSuccess: done, onError: (e) => setError(e.message) },
            );
          else create.mutate(values, { onSuccess: done, onError: (e) => setError(e.message) });
        }}
      />
    </Dialog>
  );
}
