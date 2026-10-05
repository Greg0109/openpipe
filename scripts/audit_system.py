#!/usr/bin/env python3
"""
Audit the Nix closure of a build for known vulnerabilities (vulnix) with signal-over-noise filtering.

vulnix matches package *names and versions* against the NVD, which has two consequences this script handles:

* Python packages in the closure come from PyPI wheels and are audited accurately by `pip-audit`
  (`just audit-python`); vulnix name matching only produces false positives for them, so every package
  listed in `uv.lock` is skipped here.
* Findings below `--min-score` (CVSS v3 base score, default 7.0 = high) are listed as informational
  and do not fail the audit.

Acknowledge a finding you assessed in `security/vulnix-whitelist.toml` (vulnix whitelist format).

Usage:
    python3 scripts/audit_system.py <store-path> [--min-score 7.0] [--whitelist FILE]
Exit codes: 0 clean, 1 actionable findings, 2 vulnix could not run.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent


def normalise(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def python_packages() -> set[str]:
    """Names of all packages locked by uv (audited by pip-audit instead)."""
    lock = ROOT / "uv.lock"
    if not lock.is_file():
        return set()
    return {normalise(m) for m in re.findall(r'^name = "([^"]+)"', lock.read_text(encoding="utf-8"), re.M)}


def vulnix_command() -> list[str]:
    if shutil.which("vulnix"):
        return ["vulnix"]
    if shutil.which("nix"):
        return ["nix", "run", "nixpkgs#vulnix", "--"]
    sys.exit("vulnix and nix are both missing; enter the Nix dev shell.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("path", help="store path to audit (runtime closure)")
    parser.add_argument("--min-score", type=float, default=7.0, help="CVSS v3 score that fails the audit")
    parser.add_argument("--whitelist", default=str(ROOT / "security" / "vulnix-whitelist.toml"))
    args = parser.parse_args()

    command = [*vulnix_command(), "-C", "-j"]
    if Path(args.whitelist).is_file():
        command += ["-w", args.whitelist]
    result = subprocess.run([*command, args.path], capture_output=True, text=True, check=False)  # noqa: S603
    if result.returncode not in (0, 2) or not result.stdout.strip():
        print(result.stderr or "vulnix failed", file=sys.stderr)
        return 2

    skip = python_packages()
    failing: list[tuple[str, str, float]] = []
    informational: list[tuple[str, str, float]] = []
    skipped = 0
    for item in json.loads(result.stdout):
        if normalise(item["pname"]) in skip:
            skipped += 1
            continue
        scores = item.get("cvssv3_basescore", {})
        for cve in item["affected_by"]:
            score = float(scores.get(cve, 0.0) or 0.0)
            (failing if score >= args.min_score else informational).append((item["name"], cve, score))

    def show(title: str, rows: list[tuple[str, str, float]]) -> None:
        if rows:
            print(f"\n{title}")
            for name, cve, score in sorted(rows, key=lambda r: -r[2]):
                print(f"  {score:>4.1f}  {name:<32} https://nvd.nist.gov/vuln/detail/{cve}")

    show(f"Actionable (CVSS >= {args.min_score}):", failing)
    show(f"Informational (CVSS < {args.min_score}):", informational)
    print(f"\n{len(failing)} actionable, {len(informational)} informational; "
          f"{skipped} Python packages left to pip-audit.")
    if failing:
        print("Fix: `just nix-update` (newer nixpkgs often patches it) or record a reasoned exception in "
              "security/vulnix-whitelist.toml.")
    return 1 if failing else 0


if __name__ == "__main__":
    sys.exit(main())
