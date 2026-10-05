import {
  FolderGit2,
  Gauge,
  LayoutDashboard,
  ListChecks,
  Moon,
  Play,
  Plus,
  Search,
  Settings as SettingsIcon,
  Sparkles,
  Telescope,
  Wand2,
} from "lucide-react";
import { type ReactNode, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router";
import { useSetupControls } from "../features/setup/SetupGate";
import { useRepositories } from "../hooks/queries";
import { useTheme } from "../lib/theme";
import { useRunDialog } from "./RunDialog";
import { Dialog, Kbd } from "./ui";

interface Command {
  id: string;
  label: string;
  hint?: string;
  icon: ReactNode;
  group: string;
  run: () => void;
}

export function CommandPalette({ open, onClose }: { open: boolean; onClose: () => void }) {
  const navigate = useNavigate();
  const repos = useRepositories();
  const openRun = useRunDialog();
  const [, toggleTheme] = useTheme();
  const { openWizard } = useSetupControls();
  const [query, setQuery] = useState("");
  const [index, setIndex] = useState(0);
  const listRef = useRef<HTMLUListElement>(null);

  useEffect(() => {
    if (open) {
      setQuery("");
      setIndex(0);
    }
  }, [open]);

  const commands = useMemo<Command[]>(() => {
    const go = (to: string) => () => navigate(to);
    const list: Command[] = [
      ...(repos.data ?? []).map((r) => ({
        id: `run-${r.id}`,
        label: `Run pipeline: ${r.name}`,
        hint: r.branches[0] === "*" ? "all branches" : r.branches.join(", "),
        icon: <Play size={15} />,
        group: "Run",
        run: () => openRun(r),
      })),
      {
        id: "run-any",
        label: "Run pipeline...",
        icon: <Play size={15} />,
        group: "Run",
        run: () => openRun(null),
      },
      {
        id: "explore",
        label: "Explore a URL or folder",
        icon: <Telescope size={15} />,
        group: "Run",
        run: go("/explore"),
      },
      {
        id: "add-repo",
        label: "Add repository",
        icon: <Plus size={15} />,
        group: "Run",
        run: go("/repositories?new=1"),
      },
      {
        id: "nav-dash",
        label: "Go to Dashboard",
        icon: <LayoutDashboard size={15} />,
        group: "Navigate",
        run: go("/"),
      },
      {
        id: "nav-runs",
        label: "Go to Runs",
        icon: <ListChecks size={15} />,
        group: "Navigate",
        run: go("/runs"),
      },
      {
        id: "nav-repos",
        label: "Go to Repositories",
        icon: <FolderGit2 size={15} />,
        group: "Navigate",
        run: go("/repositories"),
      },
      {
        id: "nav-debug",
        label: "Go to Debug",
        icon: <Gauge size={15} />,
        group: "Navigate",
        run: go("/debug"),
      },
      {
        id: "nav-settings",
        label: "Go to Settings",
        icon: <SettingsIcon size={15} />,
        group: "Navigate",
        run: go("/settings"),
      },
      {
        id: "theme",
        label: "Toggle theme",
        icon: <Moon size={15} />,
        group: "Preferences",
        run: toggleTheme,
      },
      {
        id: "wizard",
        label: "Re-run setup wizard",
        icon: <Wand2 size={15} />,
        group: "Preferences",
        run: openWizard,
      },
    ];
    return list;
  }, [repos.data, navigate, openRun, toggleTheme, openWizard]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return commands;
    const terms = q.split(/\s+/);
    return commands.filter((c) =>
      terms.every((t) => `${c.label} ${c.hint ?? ""} ${c.group}`.toLowerCase().includes(t)),
    );
  }, [commands, query]);

  useEffect(() => {
    setIndex((i) => Math.min(i, Math.max(0, filtered.length - 1)));
  }, [filtered.length]);

  useEffect(() => {
    listRef.current
      ?.querySelector<HTMLElement>("[data-active=true]")
      ?.scrollIntoView({ block: "nearest" });
  }, [index]);

  const exec = (c?: Command) => {
    if (!c) return;
    onClose();
    // let the palette close (focus restore) before opening another dialog
    setTimeout(c.run, 0);
  };

  return (
    <Dialog open={open} onClose={onClose} title="Command palette" size="md" palette>
      <div className="palette">
        <div className="palette-input">
          <Search size={16} aria-hidden />
          <input
            data-autofocus
            aria-label="Search commands"
            placeholder="Type a command or repository..."
            value={query}
            onChange={(e) => {
              setQuery(e.target.value);
              setIndex(0);
            }}
            onKeyDown={(e) => {
              if (e.key === "ArrowDown") {
                e.preventDefault();
                setIndex((i) => Math.min(filtered.length - 1, i + 1));
              } else if (e.key === "ArrowUp") {
                e.preventDefault();
                setIndex((i) => Math.max(0, i - 1));
              } else if (e.key === "Enter") {
                e.preventDefault();
                exec(filtered[index]);
              }
            }}
          />
          <Kbd>esc</Kbd>
        </div>
        <ul id="palette-list" ref={listRef} className="palette-list">
          {filtered.length === 0 && (
            <li className="palette-empty">
              <Sparkles size={16} /> Nothing matches "{query}"
            </li>
          )}
          {filtered.map((c, i) => (
            <li key={c.id} data-active={i === index}>
              {(i === 0 || filtered[i - 1].group !== c.group) && (
                <div className="palette-group">{c.group}</div>
              )}
              <button
                type="button"
                className="palette-item"
                onMouseMove={() => setIndex(i)}
                onClick={() => exec(c)}
              >
                <span className="palette-icon">{c.icon}</span>
                <span className="palette-label">{c.label}</span>
                {c.hint && <span className="palette-hint">{c.hint}</span>}
              </button>
            </li>
          ))}
        </ul>
      </div>
    </Dialog>
  );
}
