import hashlib
import os
import subprocess
from pathlib import Path


def _git(path: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args],
        cwd=path,
        capture_output=True,
        timeout=5,
        check=False,
    )


def get_git_context(repo_path: str | None = None, *, include_dirty: bool = True, scope_only: bool = False) -> dict:
    """Resolve the checkout, branch and current Git status for a workspace."""
    target = Path(repo_path or os.getcwd()).expanduser().resolve(strict=True)
    if not target.is_dir():
        raise ValueError("repo_path must be a directory")

    args = ["--show-toplevel"]
    if scope_only:
        args.extend(["--git-path", "HEAD"])
    root_result = _git(target, "rev-parse", *args)
    if root_result.returncode != 0:
        if b"not a git repository" not in root_result.stderr.lower():
            raise RuntimeError("Git could not resolve the workspace")
        folder_hash = hashlib.sha256(os.path.normcase(str(target)).encode("utf-8")).hexdigest()[:12]
        return {
            "repo_id": f"local-{folder_hash}", "repo_name": target.name,
            "branch": "__default__", "head_commit": None, "dirty_files": [],
            "is_git": False, "root_path": str(target),
        }

    output = root_result.stdout.rstrip(b"\r\n")
    branch = head = None
    if scope_only:
        output, head_path = output.rsplit(b"\n", 1)
        try:
            ref = (target / os.fsdecode(head_path)).read_bytes().rstrip(b"\r\n")
            if ref.startswith(b"ref: refs/heads/"):
                branch = os.fsdecode(ref[len(b"ref: refs/heads/"):])
        except OSError:
            pass
    root = Path(os.fsdecode(output)).resolve()
    if not branch:
        head_result = _git(root, "rev-parse", "--verify", "HEAD")
        head = head_result.stdout.decode().strip() if head_result.returncode == 0 else None
        branch_result = _git(root, "symbolic-ref", "--quiet", "--short", "HEAD")
        if branch_result.returncode == 0:
            branch = os.fsdecode(branch_result.stdout.rstrip(b"\r\n"))
        elif branch_result.returncode == 1 and head:
            branch = f"detached:{head}"
        else:
            raise RuntimeError("Git could not resolve the current branch")

    dirty_files = []
    if include_dirty and not scope_only:
        status = _git(root, "--no-optional-locks", "status", "--porcelain=v1", "-z", "--untracked-files=all")
        if status.returncode != 0:
            raise RuntimeError("Git could not read working tree status")
        entries = iter(filter(None, status.stdout.split(b"\0")))
        for entry in entries:
            dirty_files.append(os.fsdecode(entry[3:]))
            if b"R" in entry[:2] or b"C" in entry[:2]:
                next(entries, None)  # Porcelain -z reports the destination first.

    # Keep repository IDs compatible with databases created by earlier releases.
    repo_id = hashlib.sha256(str(root).lower().encode("utf-8")).hexdigest()[:16]
    return {
        "repo_id": repo_id, "repo_name": root.name, "branch": branch,
        "head_commit": head, "dirty_files": dirty_files,
        "is_git": True, "root_path": str(root),
    }
