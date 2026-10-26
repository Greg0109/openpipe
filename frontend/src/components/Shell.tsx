import {
  AlertTriangle,
  Command,
  FolderGit2,
  Gauge,
  LayoutDashboard,
  ListChecks,
  Menu,
  Moon,
  Pause,
  Play,
  Settings as SettingsIcon,
  Sun,
  Telescope,
  Wifi,
  WifiOff,
} from "lucide-react";
import { useEffect, useState } from "react";
import { NavLink, Outlet, useLocation } from "react-router";
import { useConnectionState } from "../api/events";
import { useSaveSettings, useSystem } from "../hooks/queries";
import { useTheme } from "../lib/theme";
import { CommandPalette } from "./CommandPalette";
import { Logo } from "./Logo";
import { useRunDialog } from "./RunDialog";
import { IconButton, Kbd } from "./ui";

const NAV = [
  { to: "/", label: "Dashboard", icon: LayoutDashboard, end: true },
  { to: "/runs", label: "Runs", icon: ListChecks },
  { to: "/repositories", label: "Repositories", icon: FolderGit2 },
  { to: "/explore", label: "Explore", icon: Telescope },
  { to: "/debug", label: "Debug", icon: Gauge },
  { to: "/settings", label: "Settings", icon: SettingsIcon },
];

export function DockerPill() {
  const { data, isLoading, isError } = useSystem();
  if (isLoading)
    return (
      <span className="health pill-skel" aria-busy="true">
        Docker...
      </span>
    );
  if (isError || !data) {
    return (
      <span className="health bad" title="Cannot reach the OpenPipe server">
        <AlertTriangle size={13} /> Server offline
      </span>
    );
  }
  const d = data.docker;
  return d.available ? (
    <span className="health ok" title={`Docker ${d.version ?? ""} (${d.mode})`}>
      <span className="health-dot" /> Docker <b>{d.mode}</b>
      {d.version && <span className="health-ver">{d.version}</span>}
    </span>
  ) : (
    <span className="health bad" title={d.error ?? "Docker engine is not available"}>
      <AlertTriangle size={13} /> Docker unavailable
    </span>
  );
}

export function AwsLoginPill() {
  const { data } = useSystem();
  if (data?.aws_token_state !== "needs_login") return null;
  return (
    <span
      className="health bad"
      title="The host's AWS SSO session has expired. Log in again from Settings."
    >
      <AlertTriangle size={13} /> AWS login needed
    </span>
  );
}

export function PauseToggle() {
  const { data } = useSystem();
  const save = useSaveSettings();
  if (!data) return null;
  const paused = data.paused;
  const title = paused
    ? "OpenPipe is paused: API, CLI and watcher runs are refused. Click to resume."
    : "Pause OpenPipe: refuse all new runs (API, CLI, watcher)";
  return (
    <button
      type="button"
      className={`btn btn-sm${paused ? " btn-primary" : ""}`}
      title={title}
      aria-pressed={paused}
      disabled={save.isPending}
      onClick={() => save.mutate({ "runner.paused": !paused })}
    >
      {paused ? <Play size={13} /> : <Pause size={13} />} {paused ? "Resume" : "Pause"}
    </button>
  );
}

function PausedBanner() {
  const { data } = useSystem();
  if (!data?.paused) return null;
  return (
    <div className="paused-banner" role="status">
      <Pause size={14} aria-hidden /> OpenPipe is paused. New runs from the API, CLI and watcher are
      refused.
    </div>
  );
}

export function ConnectionIndicator() {
  const state = useConnectionState();
  const label =
    state === "live"
      ? "Live updates connected"
      : state === "connecting"
        ? "Connecting to live updates"
        : "Live updates disconnected, retrying";
  return (
    <span className={`conn conn-${state}`} title={label} role="status" aria-label={label}>
      {state === "offline" ? <WifiOff size={14} /> : <Wifi size={14} />}
      <span className="conn-text">
        {state === "live" ? "Live" : state === "connecting" ? "Connecting" : "Offline"}
      </span>
    </span>
  );
}

export function Shell() {
  const [theme, toggleTheme] = useTheme();
  const [palette, setPalette] = useState(false);
  const [drawer, setDrawer] = useState(false);
  const openRun = useRunDialog();
  const location = useLocation();

  useEffect(() => setDrawer(false), [location.pathname]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setPalette((p) => !p);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  return (
    <div className={`shell${drawer ? " drawer-open" : ""}`}>
      <a href="#main" className="skip-link">
        Skip to content
      </a>
      <aside className="sidebar" aria-label="Primary">
        <div className="brand">
          <Logo size={30} />
          <span className="brand-name">OpenPipe</span>
        </div>
        <nav className="nav">
          {NAV.map(({ to, label, icon: Icon, end }) => (
            <NavLink
              key={to}
              to={to}
              end={end}
              className={({ isActive }) => `nav-item${isActive ? " active" : ""}`}
            >
              <Icon size={17} aria-hidden />
              <span>{label}</span>
            </NavLink>
          ))}
        </nav>
        <div className="sidebar-foot">
          <button type="button" className="nav-item" onClick={() => setPalette(true)}>
            <Command size={17} aria-hidden />
            <span>Command menu</span>
            <Kbd>{navigator.platform.includes("Mac") ? "⌘K" : "Ctrl K"}</Kbd>
          </button>
        </div>
      </aside>
      {drawer && (
        <button
          type="button"
          className="scrim"
          aria-label="Close menu"
          onClick={() => setDrawer(false)}
        />
      )}
      <div className="main-col">
        <PausedBanner />
        <header className="topbar">
          <IconButton label="Open menu" className="only-mobile" onClick={() => setDrawer(true)}>
            <Menu size={18} />
          </IconButton>
          <div className="topbar-spacer" />
          <ConnectionIndicator />
          <DockerPill />
          <AwsLoginPill />
          <PauseToggle />
          <IconButton
            label={theme === "dark" ? "Switch to light theme" : "Switch to dark theme"}
            onClick={toggleTheme}
          >
            {theme === "dark" ? <Sun size={16} /> : <Moon size={16} />}
          </IconButton>
          <button type="button" className="btn btn-primary btn-sm" onClick={() => openRun(null)}>
            <Play size={13} /> Run pipeline
          </button>
        </header>
        <main id="main" className="content">
          <Outlet />
        </main>
      </div>
      <CommandPalette open={palette} onClose={() => setPalette(false)} />
    </div>
  );
}
