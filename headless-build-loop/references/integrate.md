# Integrating finished items

Read this when the person wants finished items to reach the base without them. Without `integrate`, an item ends as a
local branch and the loop contacts no remote.

```yaml
workspace:
  base: origin/main            # required, and not a branch that is checked out somewhere
integrate:
  refresh: "git fetch origin main"
  commands: ["python tools/ship.py {branch}"]
  wait_patterns: ["Could not resolve host"]
  max_syncs: 3
  timeout_s: 14400
permissions:
  protected_paths: ["tools/**"]
```

The loop knows no push, pull request or merge. It runs these commands, in order, without a shell, in the item's worktree, and builders
still cannot push.

**What the commands have to do**

- Wait until the merge has happened, also in a merge queue: the loop looks for it once, right after they end.
- Be safe to run twice: after a crash halfway, say after a push, they run again.
- Merge only what was checked: `AUTOLOOP_HEAD` is that commit and `AUTOLOOP_BASE_COMMIT` the base it was checked with.
- Take the title from `AUTOLOOP_TITLE` and a text for a pull request from the file `AUTOLOOP_REPORT_FILE`. `{branch}`,
  `{base}`, `{name}` and `{id}` are filled in on the command line.

**What the loop does**

1. `sync`: runs `refresh`. When the base moved, merges it into the item's branch in the item's worktree. A conflict
   parks the item and leaves the branch as it was. After a clean merge all final checks and loop tasks run again, because two
   changes that merge cleanly can still break each other. Critics see only files in which the item's own change differs.
2. `finalize`, such as archiving the change.
3. `integrate`: runs `refresh` and looks whether the change is already in the base. If not, it runs the commands,
   refreshes and looks again. That decides, not the exit code: exit 0 without a merge parks the item, and an error after a merge
   counts as integrated.

| Outcome | What follows |
|---|---|
| the base moved after the checks | back to `sync`; the final commands do not run again |
| it moves again after each of `max_syncs` merges | parked; `retry` starts counting again |
| output matches `wait_patterns` | the loop waits and tries again |
| any other failure | parked with the output; `retry` starts at the merge check |
| merged, and then reverted by somebody | parked as `merge_undone`; never merged a second time |
| the base moved during the commands | integrated, with a note that the merged result itself was not checked |

An item that depends on another waits until that one is integrated and starts from the base, so there are no stacks to
rebase.

`check` refuses `integrate` without a critic, without `refresh`, with a base that is checked out, and with a script that
a builder may write, because it would run with the person's rights. Scripts that such a script loads are not followed:
protect the folder.
