"""Bind candidate builds to a verified main revision and the native workflow."""
import json
import os
import subprocess


# A manual run of the smoke workflow must not replace push CI.
CHECKS = (
    (".github/workflows/ci.yml", "push"),
    (".github/workflows/docker-smoke.yml", "push"),
    ("dynamic/github-code-scanning/codeql", "dynamic"),
    ("dynamic/dependabot/update-graph", "dynamic"),
)


def verify(revision, current, native, runs):
    if (native["path"] != ".github/workflows/native-runtime.yml"
            or native["head_sha"] != revision or native["head_branch"] != "main"
            or native["event"] != "workflow_dispatch"):
        raise ValueError("Native workflow or revision mismatch")
    # The caller already completed its bundle job, but cannot finish until we return.
    if str(native["id"]) != current and native["conclusion"] != "success":
        raise ValueError("External native run must have succeeded")
    for path, event in CHECKS:
        matching = (run for run in runs if run["path"] == path and run["event"] == event
                    and run["head_sha"] == revision and run["head_branch"] == "main")
        latest = max(matching, key=lambda run: run["id"], default=None)
        if not latest or latest["conclusion"] != "success":
            raise ValueError(f"Missing or unsuccessful main check: {path}")


def main():
    def api(endpoint):
        url = f"repos/{os.environ['GITHUB_REPOSITORY']}/{endpoint}"
        return json.loads(subprocess.check_output(["gh", "api", url], timeout=60))

    revision = os.environ["GITHUB_SHA"]
    if api("commits/main")["sha"] != revision:
        raise ValueError("Main has moved since this build started")
    native = api(f"actions/runs/{os.environ['NATIVE_RUN']}")
    runs = api(f"actions/runs?head_sha={revision}&branch=main&per_page=100")
    verify(revision, os.environ["GITHUB_RUN_ID"], native, runs["workflow_runs"])


if __name__ == "__main__":
    main()
