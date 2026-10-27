#!/usr/bin/env python3
import argparse
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

MIN_AGE_DAYS = 3
TAG_LIKE = re.compile(r"^v?\d+(\.\d+)*$")


class GithubClient:
    def __init__(self) -> None:
        self.token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or self._gh_token()

    @staticmethod
    def _gh_token() -> str | None:
        try:
            out = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True, check=True)
        except (OSError, subprocess.CalledProcessError):
            return None
        return out.stdout.strip() or None

    def rev_before(self, owner: str, repo: str, ref: str | None, until: str) -> str | None:
        url = f"https://api.github.com/repos/{owner}/{repo}/commits?per_page=1&until={until}"
        if ref:
            url += f"&sha={ref}"
        config = f'header = "Accept: application/vnd.github+json"\n'
        if self.token:
            config += f'header = "Authorization: Bearer {self.token}"\n'
        result = subprocess.run(
            ["curl", "--fail", "--location", "--silent", "--show-error", "--max-time", "30", "--config", "-", url],
            input=config,
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            sys.exit(f"github request failed for {owner}/{repo}: {result.stderr.strip()}")
        commits = json.loads(result.stdout)
        if not isinstance(commits, list):
            sys.exit(f"unexpected github response for {owner}/{repo}: {str(commits)[:200]}")
        return commits[0]["sha"] if commits else None


class AgedFlakeUpdater:
    def __init__(self, flake_dir: Path, min_age_days: int, only: list[str]) -> None:
        self.flake_dir = flake_dir
        self.only = only
        self.cutoff = (datetime.now(timezone.utc) - timedelta(days=min_age_days)).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.github = GithubClient()

    def _root_originals(self) -> dict[str, dict]:
        lock = json.loads((self.flake_dir / "flake.lock").read_text())
        nodes = lock["nodes"]
        originals = {}
        for name, target in nodes["root"]["inputs"].items():
            if isinstance(target, list):
                continue
            originals[name] = nodes[target].get("original", {})
        return originals

    def _overrides(self) -> list[str]:
        originals = self._root_originals()
        names = self.only or list(originals)
        unknown = [n for n in names if n not in originals]
        if unknown:
            sys.exit(f"unknown inputs: {', '.join(unknown)}")
        args = []
        for name in names:
            original = originals[name]
            if original.get("type") != "github":
                print(f"skip {name}: not a github input")
                continue
            ref = original.get("ref") or original.get("rev")
            if ref and TAG_LIKE.match(ref):
                print(f"skip {name}: pinned to {ref}")
                continue
            owner, repo = original["owner"], original["repo"]
            rev = self.github.rev_before(owner, repo, ref, self.cutoff)
            if not rev:
                print(f"skip {name}: no commit older than {self.cutoff}")
                continue
            print(f"{name}: {owner}/{repo} -> {rev[:12]}")
            args += ["--override-input", name, f"github:{owner}/{repo}/{rev}"]
        return args

    def run(self) -> int:
        args = self._overrides()
        if not args:
            return 0
        return subprocess.run(["nix", "flake", "lock", *args], cwd=self.flake_dir).returncode


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("inputs", nargs="*")
    parser.add_argument("--min-age-days", type=int, default=MIN_AGE_DAYS)
    parser.add_argument("--flake-dir", type=Path, default=Path.cwd())
    options = parser.parse_args()
    return AgedFlakeUpdater(options.flake_dir, options.min_age_days, options.inputs).run()


if __name__ == "__main__":
    sys.exit(main())
