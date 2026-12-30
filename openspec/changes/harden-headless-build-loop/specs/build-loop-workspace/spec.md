# Build loop workspace

## ADDED Requirements

### Requirement: Worktree per item
The loop SHALL build each item in its own git worktree, outside the repository, on a branch of its own. It SHALL NOT change files in the person's checkout, apart from its own state folder.

#### Scenario: Starting an item afresh
- **WHEN** an item is started with `--fresh` and its old branch still exists
- **THEN** the old branch is unchanged, and the item gets a new branch name

#### Scenario: Uncommitted work in the checkout
- **WHEN** the person has uncommitted and untracked files in the checkout and an item is built
- **THEN** those files are unchanged and are not in any of the loop's commits

#### Scenario: Project without git
- **WHEN** the project is not a git repository
- **THEN** `autoloop check` exits with an error that suggests `git init`

#### Scenario: Plan not committed
- **WHEN** an item's plan documents have uncommitted changes in the checkout
- **THEN** the item is not started, and the message names the files to commit

#### Scenario: Plan missing from the starting branch
- **WHEN** an item starts from a dependency's branch that does not contain its plan
- **THEN** the item is not started, and the message names the plan and the branch

#### Scenario: Preparation of a new worktree
- **WHEN** the config lists setup commands and a worktree is created
- **THEN** they run once in it before the first round, and a failure parks the item with their output

### Requirement: Commit only the item's own files
After a task group passes its checks, the loop SHALL commit it, staging files by name. A tracked file changed outside the allowed paths SHALL fail the round. A new file outside them SHALL NOT be committed, SHALL be reported, and SHALL be out of the way when the item's final checks run.

#### Scenario: Tracked file outside the allowed paths
- **WHEN** a command run by the builder changes `README.md` and only `src/**` is allowed
- **THEN** nothing is committed, the feedback names the file, and it is restored before the next round

#### Scenario: Source file that git ignores
- **WHEN** `.gitignore` holds `cache/` and the builder writes `src/cache/store.py`
- **THEN** the round fails, and the feedback names the file

#### Scenario: Source file in the wrong place
- **WHEN** the builder adds `util.py` outside the allowed paths and the tests need it
- **THEN** it is not committed, and the final checks fail because it is missing

#### Scenario: File left by a check
- **WHEN** the builder or the loop runs a validator that writes `.coverage`, in two rounds
- **THEN** both rounds pass, the file is not committed, and the report names it once

#### Scenario: File made by setup
- **WHEN** a setup command creates an untracked file that the final checks need
- **THEN** the file is still there during the final checks, and is never committed

#### Scenario: Generated file
- **WHEN** a build changes `package-lock.json` and the project lists it as generated
- **THEN** it is committed with the group, and critics receive its changes

#### Scenario: Commit hook refuses
- **WHEN** the project's commit hook rejects the commit
- **THEN** the round fails with the hook's output, and the hook is not bypassed

### Requirement: Dependent items build on each other
An item that depends on a finished item whose branch is not in the base branch SHALL start from that branch. With several such branches that do not contain one another, the item SHALL wait for the person to integrate them.

#### Scenario: One unmerged dependency
- **WHEN** item B depends on finished item A, which is not merged
- **THEN** B's branch starts at A's last commit, and B's review covers only B's changes

#### Scenario: Dependency was squash-merged
- **WHEN** a dependency's branch was squash-merged into the base
- **THEN** the dependent item starts from the base

#### Scenario: Merge that cannot be recognised
- **WHEN** the person marks an item as integrated
- **THEN** items that depend on it start from the base

#### Scenario: Two unmerged dependencies
- **WHEN** item C depends on A and B, on separate unmerged branches
- **THEN** C waits, and the report names the branches to merge

### Requirement: Nothing leaves the machine through the loop
The loop SHALL NOT push, open a pull request or merge. A finished item SHALL end as a local branch named in the report.

#### Scenario: Item finished
- **WHEN** an item is done
- **THEN** the report names its branch, base and last commit, and no remote was contacted by the loop

### Requirement: Clean up without losing work
The loop SHALL remove its own temporary files after each step and an item's worktree when the item is done, unless the project chooses to keep it longer. It SHALL NOT remove a worktree in which a tracked file is changed or an unknown file is left, delete a branch, or remove anything that it did not create or was not configured to remove.

#### Scenario: Temporary files of a step
- **WHEN** a validator writes 500 MB to the temporary folder and then fails
- **THEN** those files are gone before the next step starts

#### Scenario: Item done
- **WHEN** an item is done and its branch exists only locally
- **THEN** its worktree and build output are removed, and its branch still holds every commit

#### Scenario: Files from setup and tests
- **WHEN** a done item's worktree holds a file made by setup, a submodule and a `.coverage` from the final checks
- **THEN** the worktree is removed, and `.coverage` is kept with the item's logs

#### Scenario: Linked folder
- **WHEN** setup linked `node_modules` to a folder outside the worktree
- **THEN** that folder is unchanged after the worktree is removed

#### Scenario: Parked item that goes on
- **WHEN** a parked item without uncommitted changes lost its worktree and is retried
- **THEN** the worktree is made again from its branch, setup included

#### Scenario: Kept worktrees
- **WHEN** the person runs `autoloop clean`
- **THEN** it lists the loop's remaining worktrees with their size, and removes those that hold no uncommitted changes

#### Scenario: Parked item with unsaved work
- **WHEN** an item is parked with uncommitted changes
- **THEN** its worktree stays, and the report names its size

#### Scenario: Left behind by a crash
- **WHEN** the loop was killed during a step and is started again
- **THEN** that step's temporary files are removed

#### Scenario: Folder still in use
- **WHEN** a program still uses a file in a folder that is to be removed
- **THEN** the item's result does not change, and the loop tries again before the next step

### Requirement: Project-specific cleanup
The loop SHALL run the cleanup commands that the project configures after an item and after a run, and SHALL give every command it starts the names of the project and the item, so that a project can mark and find what it created.

#### Scenario: Containers of an item
- **WHEN** a validator labels its containers with the item's name and the project's cleanup removes that label
- **THEN** only those containers are removed

#### Scenario: Cleanup needs the worktree
- **WHEN** the project's cleanup after an item reads a file in the worktree
- **THEN** it runs before the worktree is removed

#### Scenario: Cleanup fails
- **WHEN** a cleanup command exits with an error
- **THEN** the item stays done, and the report shows the error

#### Scenario: Large Docker disk file
- **WHEN** Docker's disk file is larger than the configured warning size
- **THEN** the status names the file and its size, and the loop does not stop Docker or compact it
