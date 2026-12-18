"""Read the approved prebuilt release set. No builds, publication or registry overrides."""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
import os
import re
import subprocess
from pathlib import Path
import tomllib

if __package__:
    from .release_images import canonical, repositories, require, validate_lock, verify_remote
else:
    from release_images import canonical, repositories, require, validate_lock, verify_remote


def approved_lock():
    env = os.environ
    version = tomllib.loads((Path(__file__).resolve().parents[1] / "pyproject.toml").read_text("utf-8"))
    tag = "v" + version["project"]["version"]
    lock = json.loads(env["APPROVED_IMAGE_LOCK"])
    validate_lock(lock, tag)
    require(lock.keys() == {"tag", "revision", "native_sha256", "images"}
            and env["GITHUB_REF"] == "refs/tags/" + tag and env["GITHUB_REF_NAME"] == tag
            and lock["revision"] == env["GITHUB_SHA"] and lock["native_sha256"] == env["NATIVE_SHA"]
            and sha256(canonical(lock)).hexdigest() == env["APPROVED_IMAGE_SHA"], "Unapproved prebuilt image set")
    return lock


def verify_candidate(lock, run, published_tags):
    require(run["path"] == ".github/workflows/container.yml" and run["event"] in ("push", "workflow_dispatch")
            and run["head_sha"] == lock["revision"] and run["status"] == "completed"
            and run["conclusion"] == "success", "Expected a successful candidate run for this workflow and revision")
    stable = re.compile(r"v([0-9]+)\.([0-9]+)\.([0-9]+)")
    current = stable.fullmatch(lock["tag"])
    require(current, "Only stable versions may update latest")
    version = tuple(map(int, current.groups()))
    for tag in published_tags:
        match = stable.fullmatch(tag)
        require(not match or tuple(map(int, match.groups())) <= version,
                f"Refusing to replace a newer release ({tag}) with {lock['tag']}")


def check_run(lock):
    run_id = os.environ["CANDIDATE_RUN"]
    require(re.fullmatch("[0-9]+", run_id), "Invalid candidate run ID")
    repo = "repos/" + os.environ["GITHUB_REPOSITORY"]
    run = subprocess.check_output(["gh", "api", f"{repo}/actions/runs/{run_id}"], timeout=60)
    tags = subprocess.check_output([
        "gh", "api", f"{repo}/releases?per_page=100", "--paginate", "--jq",
        ".[] | select(.draft == false and .prerelease == false) | .tag_name",
    ], text=True, timeout=120)
    verify_candidate(lock, json.loads(run), tags.splitlines())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--cpu", action="store_true", help="Print only the pinned Docker Hub smoke reference")
    mode.add_argument("--stage", type=Path, help="Verify both public registries and save the approved lock")
    mode.add_argument("--check", type=Path, help="Reject a substituted or stale candidate artifact")
    args = parser.parse_args()
    lock = approved_lock()
    if args.cpu:
        print("maxblack777/angevoice-cpu@" + lock["images"]["cpu"])
    elif args.stage:
        owner = os.environ["GITHUB_REPOSITORY_OWNER"].lower()
        for profile, repo, digest in repositories(owner, lock["images"]):
            verify_remote(f"{repo}@{digest}", profile, digest)
        args.stage.write_bytes(canonical(lock))
    else:
        require(args.check.read_bytes() == canonical(lock), "Candidate artifact differs from approved lock")
        check_run(lock)


if __name__ == "__main__":
    main()
