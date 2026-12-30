"""Everything the loop does with git: worktrees, changed files, commits, merges.

The loop writes only in its own worktrees and only makes local branches and commits. It never
fetches, pushes or changes the person's checkout.
"""
from __future__ import annotations

import os
import shutil
import stat
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import procs
from policy import glob_match

COMMIT_TIMEOUT_S = 1800  # a project's commit hook may run checks
TRAILER = "Autoloop-Step"
MIN_GIT = (2, 41)        # --attr-source


class GitError(RuntimeError):
    pass


def git(cwd: Path, *args: str, stdin: str | None = None, ok=(0,), literal: bool = True) -> str:
    cp = _git(cwd, *args, stdin=stdin, literal=literal)
    if cp.returncode not in ok:
        raise GitError(f"git {' '.join(args[:4])}: {(cp.stderr or cp.stdout).strip()[-800:]}")
    return cp.stdout


def _git(cwd: Path, *args: str, stdin: str | None = None, literal: bool = True) -> subprocess.CompletedProcess:
    """Text both ways, but without newline translation: a lone \\r in a file is not a line end."""
    cp = subprocess.run(["git", "-c", "core.quotepath=off", *args], cwd=cwd, env=_env(literal), capture_output=True,
                        input=(stdin or "").encode("utf-8", "surrogateescape"))
    cp.stdout, cp.stderr = (b.decode("utf-8", "surrogateescape") for b in (cp.stdout, cp.stderr))
    return cp


def _env(literal: bool = True) -> dict:
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE")}
    if literal:  # a file name such as `[x].txt` is a name, not a pattern; check-ignore refuses this
        env["GIT_LITERAL_PATHSPECS"] = "1"
    return {**env, "GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C"}


# --------------------------------------------------------------------------- facts

def version() -> tuple[int, ...]:
    words = subprocess.run(["git", "--version"], capture_output=True, text=True).stdout.split()
    return tuple(int(x) for x in words[2].split(".")[:2]) if len(words) > 2 else (0,)


def problem(project: Path) -> str | None:
    """Why the loop cannot work in this folder, or None."""
    if not procs.find_program("git"):
        return "git is not installed"
    if version() < MIN_GIT:
        return f"git {'.'.join(map(str, version()))} is too old; {'.'.join(map(str, MIN_GIT))} or later is needed"
    cp = _git(project, "rev-parse", "--show-toplevel")
    if cp.returncode:
        return "this is not a git repository; run `git init` and make a first commit"
    if Path(cp.stdout.strip()).resolve() != project.resolve():
        return f"run the loop from the top folder of the repository, {cp.stdout.strip()}"
    if resolve(project, "HEAD") is None:
        return "the repository has no commit yet"
    return None


def resolve(cwd: Path, ref: str) -> str | None:
    cp = _git(cwd, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")
    return cp.stdout.strip() or None


def current_branch(cwd: Path) -> str | None:
    return _git(cwd, "symbolic-ref", "--quiet", "--short", "HEAD").stdout.strip() or None


def is_ancestor(cwd: Path, old: str, new: str) -> bool:
    return _git(cwd, "merge-base", "--is-ancestor", old, new).returncode == 0


def file_at(cwd: Path, rev: str, path: str) -> str | None:
    cp = _git(cwd, "show", f"{rev}:{path}")
    return cp.stdout if cp.returncode == 0 else None


def branch_checked_out(project: Path, branch: str) -> str | None:
    """The folder in which a local branch is checked out, or None."""
    folder = None
    for line in git(project, "worktree", "list", "--porcelain").splitlines():
        if line.startswith("worktree "):
            folder = line[9:]
        elif line == f"branch refs/heads/{branch}":
            return folder
    return None


# --------------------------------------------------------------------------- changed files

@dataclass
class Changes:
    """Files that differ from HEAD, sorted by what may happen with them."""
    commit: list[str] = field(default_factory=list)      # belong to the item
    protected: list[str] = field(default_factory=list)   # deny_paths: stops the item
    outside: list[str] = field(default_factory=list)     # tracked, but not the item's: fails the round
    strays: list[str] = field(default_factory=list)      # untracked, not the item's: never committed


def status(wt: Path) -> list[tuple[str, bool]]:
    """(path, tracked) for each file that differs from HEAD, whatever the index holds."""
    out = git(wt, "status", "--porcelain=v1", "-z", "--untracked-files=all", "--no-renames",
              "--ignore-submodules=untracked")
    return [(e[3:], not e.startswith("??")) for e in out.split("\0") if e]


def changes(wt: Path, allowed: list[str], denied: list[str], from_setup: set[str] = frozenset(), guarded: list[str] = ()) -> Changes:
    """`denied` stops the item; `guarded` is simply not the item's, even inside `allowed`."""
    res = Changes()
    for path, tracked in status(wt):
        if path in from_setup:
            continue
        if glob_match(path, denied):
            res.protected.append(path)
        elif glob_match(path, allowed) and not glob_match(path, list(guarded)):
            res.commit.append(path)
        else:
            (res.outside if tracked else res.strays).append(path)
    return res


def ignored(wt: Path, paths: list[str]) -> list[str]:
    """Which of these files git ignores: they would be neither committed nor reviewed."""
    if not paths:
        return []
    names = "\0".join(f"./{p}" for p in paths) + "\0"
    out = git(wt, "check-ignore", "-z", "--stdin", stdin=names, ok=(0, 1), literal=False)
    return [p[2:] for p in out.split("\0") if p]


def relative(wt: Path, path: str) -> str | None:
    """A path as git names it, or None outside the worktree."""
    full = Path(path) if Path(path).is_absolute() else wt / path
    try:
        return Path(os.path.realpath(full)).relative_to(os.path.realpath(wt)).as_posix()
    except ValueError:
        return None


def restore(wt: Path, paths: list[str]) -> None:
    """Put tracked files of the loop's own worktree back to HEAD."""
    if paths:
        git(wt, "restore", "--source=HEAD", "--staged", "--worktree", "--pathspec-from-file=-",
            "--pathspec-file-nul", stdin="\0".join(paths) + "\0")


def move_aside(wt: Path, paths: list[str], to: Path) -> None:
    for p in paths:
        target = to / p
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            target.unlink()
        shutil.move(str(wt / p), str(target))
        for folder in (wt / p).parents:  # a command that finds its target folder there may refuse to run
            if folder == wt or any(folder.iterdir()):
                break
            folder.rmdir()


def back_to_head(wt: Path, aside: Path, from_setup: set[str] = frozenset()) -> None:
    """Undo everything since the last commit in the loop's own worktree; unknown files are kept aside."""
    git(wt, "reset", "-q")
    changed = status(wt)
    restore(wt, [p for p, tracked in changed if tracked])
    move_aside(wt, [p for p, tracked in changed if not tracked and p not in from_setup], aside)


# --------------------------------------------------------------------------- commits

def commit(wt: Path, paths: list[str], message: str, step_id: str, log: Path) -> tuple[bool, str]:
    """Commit these files, staged by name. (True, commit id or "") or (False, the hook's output)."""
    git(wt, "reset", "-q")  # whatever an agent put in the index does not count
    if paths:
        git(wt, "add", "-A", "--pathspec-from-file=-", "--pathspec-file-nul", stdin="\0".join(paths) + "\0")
    if _git(wt, "diff", "--cached", "--quiet").returncode == 0:
        return True, ""
    msg = Path(f"{log}.message")
    msg.parent.mkdir(parents=True, exist_ok=True)
    msg.write_text(f"{message}\n\n{TRAILER}: {step_id}\n", encoding="utf-8")
    r = procs.run(["git", "commit", "-q", "-F", str(msg)], None, wt, COMMIT_TIMEOUT_S, log)
    if r["code"] != 0:
        git(wt, "reset", "-q")
        return False, (r["stdout"] + "\n" + r["stderr"]).strip()
    return True, resolve(wt, "HEAD") or ""


def staged_tree(wt: Path, paths: list[str]) -> str:
    """The tree that a commit of these files has, before a commit hook gets at them."""
    git(wt, "reset", "-q")
    if paths:
        git(wt, "add", "-A", "--pathspec-from-file=-", "--pathspec-file-nul", stdin="\0".join(paths) + "\0")
    out = git(wt, "write-tree").strip()
    git(wt, "reset", "-q")
    return out


def merge_base(project: Path, a: str, b: str) -> str | None:
    cp = _git(project, "merge-base", a, b)
    return cp.stdout.strip() if cp.returncode == 0 else None


def commit_of_step(cwd: Path, base: str, step_id: str, branch: str = "HEAD") -> str | None:
    """The commit that a step already made before the loop was stopped."""
    out = git(cwd, "log", f"--format=%H %(trailers:key={TRAILER},valueonly,separator=%x20)", f"{base}..{branch}")
    for line in out.splitlines():
        sha, _, steps = line.partition(" ")
        if step_id in steps.split():
            return sha
    return None


# --------------------------------------------------------------------------- merges

MERGED, NOT_MERGED, UNSURE = "merged", "not merged", "unsure"
MAX_NAMES = 200  # that fit on a command line


def merge_state(project: Path, start: str, tip: str, base: str) -> tuple[str, str | None]:
    """Did the base take in everything between `start` and `tip`? (state, the commit that did).

    An ancestor covers a normal merge. A squash merge is recognised by its result: applying the
    item's own changes to that commit changes nothing, or applying them to its parent gives
    exactly that commit, which also holds when a repeated line makes the first one conflict. Each commit since the start is compared,
    because the base may change the same lines later. UNSURE: a commit did take them in, but the
    base of today would change if they were applied again, so somebody took them out, wholly or
    in part. Neither merging again nor going on is safe then, and the person has to say.
    """
    if start == tip:
        return NOT_MERGED, None
    commits = git(project, "rev-list", "--first-parent", "--reverse", f"{start}..{base}").split()
    if is_ancestor(project, tip, base):  # the first commit of the base that holds it: a later one may have taken it out
        found = next((c for c in commits if is_ancestor(project, tip, c)), resolve(project, base))
    else:
        found = None
        for c in commits:
            if tree(project, c) in (_applied(project, start, tip, c), _applied(project, start, tip, f"{c}^1")):
                found = c
                break
    if not found:
        return NOT_MERGED, None
    files = [p for p in git(project, "diff", "--name-only", "-z", "--no-renames", start, tip).split("\0") if p]
    if not git(project, "diff", "--name-only", "--no-renames", found, base, "--", *files[:MAX_NAMES]).strip() \
            and len(files) <= MAX_NAMES:
        return MERGED, found  # nobody touched the item's files since
    again = _applied(project, start, tip, base)
    return (UNSURE if again and again != tree(project, base) else MERGED), found


def _applied(project: Path, start: str, tip: str, onto: str) -> str | None:
    """The tree of `onto` with the changes from `start` to `tip`; None when they conflict."""
    cp = _git(project, "merge-tree", "--write-tree", f"--merge-base={start}", onto, tip)
    return cp.stdout.split("\n")[0] if cp.returncode == 0 else None


def tree(cwd: Path, rev: str) -> str:
    return git(cwd, "rev-parse", f"{rev}^{{tree}}").strip()


def abort_merge(wt: Path) -> None:
    """End a merge that a stopped loop left halfway; without one, git only says so."""
    _git(wt, "merge", "--abort")


def merge_base_in(wt: Path, base: str, step_id: str) -> list[str]:
    """Merge a moved base into the item's branch. Returns the files in conflict; then nothing changed."""
    abort_merge(wt)
    cp = _git(wt, "merge", "--no-ff", "--no-edit", "-m",
              f"Merge the moved base into this item\n\n{TRAILER}: {step_id}", base)
    if cp.returncode == 0:
        return []
    files = [p for p in git(wt, "diff", "--name-only", "--diff-filter=U", "-z").split("\0") if p]
    abort_merge(wt)
    return files or [(cp.stderr or cp.stdout).strip()[-500:]]


# --------------------------------------------------------------------------- worktrees

def free_branch(project: Path, name: str) -> str:
    """`name`, or `name-2` and so on when it exists: the loop never deletes or reuses a branch."""
    n, candidate = 1, name
    while resolve(project, f"refs/heads/{candidate}"):
        n += 1
        candidate = f"{name}-{n}"
    return candidate


def add_worktree(project: Path, path: Path, branch: str, base: str) -> None:
    """A worktree on `branch`, which is made from `base` when it does not exist yet."""
    git(project, "worktree", "prune")
    path.parent.mkdir(parents=True, exist_ok=True)
    if resolve(project, f"refs/heads/{branch}"):
        git(project, "worktree", "add", "-q", str(path), branch)
    else:
        git(project, "worktree", "add", "-q", "--no-track", "-b", branch, str(path), base)


def unsaved(wt: Path, from_setup: set[str] = frozenset()) -> list[str]:
    """Files that would be lost with the worktree. Files that git ignores are build output."""
    return [p for p, _ in status(wt) if p not in from_setup]


def remove_worktree(project: Path, path: Path, from_setup: set[str] = frozenset()) -> None:
    """Remove a worktree without unsaved work. Links in it are removed, never followed.

    Raises GitError with unsaved work, and OSError or GitError when a file is in use.
    """
    if (path / ".git").exists():
        left = unsaved(path, from_setup)
        if left:
            raise GitError(f"{path} holds unsaved work: {', '.join(left[:5])}")
        _unlink_links(path)
        # --force: git refuses files from setup and submodules, which were judged above
        cp = _git(project, "worktree", "remove", "--force", str(path))
        if cp.returncode and (path / ".git").exists():
            raise GitError(cp.stderr.strip())
    if path.exists():
        shutil.rmtree(path, onerror=_writable_and_again)
    git(project, "worktree", "prune")


def _unlink_links(folder: Path) -> None:
    for entry in list(os.scandir(folder)):
        if entry.is_symlink() or _is_junction(entry):
            try:
                os.unlink(entry.path)
            except OSError:
                os.rmdir(entry.path)  # a link to a folder on Windows
        elif entry.is_dir(follow_symlinks=False):
            _unlink_links(Path(entry.path))


def _is_junction(entry: os.DirEntry) -> bool:
    tag = getattr(entry.stat(follow_symlinks=False), "st_reparse_tag", 0)
    return tag == getattr(stat, "IO_REPARSE_TAG_MOUNT_POINT", -1)


def _writable_and_again(func, path, _exc) -> None:
    os.chmod(path, stat.S_IWRITE)
    func(path)


def folder_size(path: Path) -> int:
    total = 0
    for root, dirs, files in os.walk(path):
        for f in files:
            try:
                total += os.lstat(os.path.join(root, f)).st_size
            except OSError:
                continue
    return total
