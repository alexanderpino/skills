# Build loop execution

## ADDED Requirements

### Requirement: Fresh session per agent call
The loop SHALL start every builder, critic and advisor call in a new session that contains nothing from earlier calls except what the loop puts in its prompt.

#### Scenario: Second round of an item
- **WHEN** a second build round starts for the same item
- **THEN** the builder is started without a session to resume
- **AND** its prompt contains the handover and the unresolved findings of the round before

#### Scenario: Removed setting
- **WHEN** the config contains `builder.resume`
- **THEN** `autoloop check` exits with an error that names the key and says rounds always start fresh

### Requirement: One task group per build round
A build round SHALL cover the first task group that has open tasks. A task list without groups SHALL count as one group. The round limit and stall detection SHALL apply per group.

#### Scenario: Three groups
- **WHEN** an item has groups 1 to 3 and group 1 is finished
- **THEN** the next round's prompt lists only the open tasks of group 2

#### Scenario: Task removed or reworded
- **WHEN** the builder deletes, rewords or moves a task instead of ticking it
- **THEN** the round fails before any other check, and the feedback names the task

#### Scenario: Checklist with several items
- **WHEN** two items are sections of one checklist file
- **THEN** a round for one item never lists tasks of the other

#### Scenario: Tasks ticked outside the group
- **WHEN** the builder ticks a task of a later group
- **THEN** the round fails, and the feedback names that task

### Requirement: Tasks for the loop and for the person
A task marked for the loop or for the person SHALL NOT be given to a builder, and a builder that ticks one SHALL fail the round. The loop SHALL run only commands from the config for such tasks, never text from a plan. An item SHALL NOT be finalized or integrated while a task for the person is open.

#### Scenario: Task for the loop
- **WHEN** a task is marked `[loop:bench]` and the config has a command `bench`
- **THEN** that command runs after the final checks and before the review, and the critics receive the end of its output

#### Scenario: Command that the config does not have
- **WHEN** a task is marked `[loop:deploy]` and the config has no command `deploy`
- **THEN** nothing is run for it, `autoloop check` names the task, and the plan is not approved

#### Scenario: Result after a fix
- **WHEN** a loop task succeeded and a fix changes the code afterwards
- **THEN** the task's command runs again before the next review

#### Scenario: Task for the person
- **WHEN** group 1 of 2 is finished except for a task marked `[person]`
- **THEN** group 2 is built, and after the review an inbox entry names the task, the branch, the commit and the worktree
- **AND** the item is not finalized until the person closes the task

#### Scenario: Person finds a fault
- **WHEN** the person rejects a task marked for them with a reason
- **THEN** a fix round starts with that reason, and after it a new entry asks for the same task

#### Scenario: Number that now names another task
- **WHEN** the person closed task 3.2 and a corrected plan gives that number to another task for the person
- **THEN** the new task gets its own inbox entry and is open until it is closed itself

#### Scenario: Nothing to close
- **WHEN** the person closes a task for which no entry is open
- **THEN** the command exits with an error and nothing changes

#### Scenario: Loop task changes a file
- **WHEN** the command of a loop task changes a tracked file
- **THEN** the file is put back, and the report names it

#### Scenario: Builder ticks a marked task
- **WHEN** the builder ticks a task marked `[loop:bench]` or `[person]`
- **THEN** the round fails, and the feedback names that task

### Requirement: Finalizing in several steps
The loop SHALL run a framework's final commands in the configured order, then the validators marked for that moment, and SHALL put the result in one commit. When a command or a validator fails, it SHALL commit nothing and park the item.

#### Scenario: Index after archiving
- **WHEN** the final commands are an archive command and a command that writes an index
- **THEN** one commit holds both results

#### Scenario: Marked tasks and archiving
- **WHEN** an item has a finished loop task and its final command moves the task list
- **THEN** the moved task list has that task ticked

#### Scenario: Check after the final commands fails
- **WHEN** a validator marked for finalizing fails
- **THEN** nothing is committed, the item is parked with the output, and a retry starts from the last commit

#### Scenario: Stopped between two final commands
- **WHEN** the loop is killed after the first of two final commands and started again
- **THEN** both run from the beginning, and there is one commit with the correct result

### Requirement: Fix rounds are limited
The loop SHALL count every round that repairs a finished item, whether checks or critics asked for it, and SHALL park the item when the configured number is reached.

#### Scenario: Final check that never passes
- **WHEN** a validator for the end of the item fails after every fix
- **THEN** the item is parked after the configured number of fix rounds, although no critic was called

#### Scenario: Fix without changes
- **WHEN** a fix round changes nothing and its checks pass
- **THEN** no commit is made, and the critics are asked again about their open findings

### Requirement: Bounded handover
After each round the loop SHALL write a handover with the finished groups, their commits, the last check results and the builder's own notes. Notes SHALL be limited to 4,000 characters. Critics SHALL NOT receive the notes.

#### Scenario: Notes that are too long
- **WHEN** the builder leaves 9,000 characters of notes
- **THEN** the note is refused with the limit, and the builder can leave a shorter one

#### Scenario: Critic prompt
- **WHEN** a critic is called after a round with notes
- **THEN** its prompt contains none of the notes' text

### Requirement: Cheapest check first
The loop SHALL run checks in this order and stop at the first failure: changes to the plan, open tasks of the group, files outside the allowed paths, the framework's validation, then the project's validators in configured order. Validators marked for the end of the item SHALL run only when every group is finished.

#### Scenario: Open tasks remain
- **WHEN** a round ends with an open task in its group
- **THEN** no validator command is started
- **AND** the feedback lists the open tasks

#### Scenario: Validator for the end of the item
- **WHEN** group 1 of 2 is finished
- **THEN** a validator marked for the end of the item is not run

### Requirement: Temporary failures do not use up attempts
The loop SHALL tell apart temporary failures (usage limit, overload, connection loss), failures that need the person (sign-in, billing, unknown model) and failed work. Only failed work SHALL count towards the round limit.

#### Scenario: Usage limit with a reset time
- **WHEN** an agent call ends because of a usage limit that reports its reset time
- **THEN** the loop saves that it waits and until when, and repeats the call after that time
- **AND** the item's number of rounds is unchanged

#### Scenario: Reset time in the past
- **WHEN** a limit reports a reset time that has already passed, several times in a row
- **THEN** the loop pauses at least one minute, and longer each time

#### Scenario: No connection
- **WHEN** an agent call fails without any response from its provider
- **THEN** the loop waits and repeats it, and the item's number of rounds is unchanged

#### Scenario: Connection dropped and recovered
- **WHEN** an agent call reports a dropped connection, goes on, and then ends because it reached its turn limit
- **THEN** it counts as a round

#### Scenario: Limit for one model
- **WHEN** a provider reports a limit for one of its models
- **THEN** steps that use another model of that provider go on

#### Scenario: Temporary failure without a reset time
- **WHEN** an agent call fails with an overload that reports no reset time
- **THEN** the loop repeats it after growing pauses, up to the configured longest wait
- **AND** after that wait the item is parked as waiting, not failed

#### Scenario: Sign-in expired
- **WHEN** an agent call fails because its sign-in is no longer valid
- **THEN** the run stops with a message naming the provider, and no further item is started

#### Scenario: Unknown failure
- **WHEN** an agent call fails in a way the loop does not recognise
- **THEN** it counts as failed work, so that the loop cannot wait forever

### Requirement: A run ends when only the person can continue
The loop SHALL keep running while an item can go on or has a known time to go on. When every open item needs the person, it SHALL write the report and exit with a code of its own.

#### Scenario: Only approvals are left
- **WHEN** two items wait for approval and the only other open item depends on one of them
- **THEN** the run exits with code 3, and the report names both

#### Scenario: Approval during a run
- **WHEN** the person approves an item while the loop works on another
- **THEN** the approved item is built in the same run

#### Scenario: Approval while waiting for a limit
- **WHEN** the loop waits five days for one item's usage limit and the person approves another item that does not need that limit
- **THEN** the other item starts within a minute

### Requirement: Limited number of open items
The loop SHALL NOT start a new item while the configured number of its items is open; the default SHALL be 3. An item is open until its branch is merged.

#### Scenario: Limit reached
- **WHEN** two items are done but not merged, one is parked, and a fourth is ready
- **THEN** the fourth is not started, the run exits with code 3, and the message names the branches to merge and the open question

#### Scenario: Several plans approved together
- **WHEN** the limit is two and the person approves five plans at once
- **THEN** two are built and the other three wait until a branch is merged

#### Scenario: Open item can go on
- **WHEN** the limit is reached and one open item has a finding to fix
- **THEN** the loop goes on with that item

#### Scenario: The person's own branches
- **WHEN** the person has ten branches of their own
- **THEN** they do not count

### Requirement: Enough disk space
The loop SHALL check the free disk space before each step and stop the run below the configured minimum.

#### Scenario: Disk nearly full
- **WHEN** free space is below the minimum before a round
- **THEN** no agent is started, and the message gives the free space and the minimum

### Requirement: Resume at the interrupted step
The loop SHALL save its position before and after every step. After a crash, a restart SHALL continue at the interrupted step, SHALL NOT repeat a finished step and SHALL NOT count the interrupted one as a failed attempt.

#### Scenario: Stopped during a build round
- **WHEN** the loop is killed during a build round and started again
- **THEN** that round is started again in the same workspace, with a note that it was interrupted
- **AND** the number of rounds is the same as before the restart

#### Scenario: Stopped between commit and save
- **WHEN** the loop is killed after a group's commit but before saving it
- **THEN** the restart recognises the commit and makes no second one

#### Scenario: Stopped while a framework finishes the item
- **WHEN** the loop is killed after `openspec archive` moved the plan but before the commit
- **THEN** the restart finishes the item, with one commit for it

#### Scenario: Stopped after the final commit
- **WHEN** the loop is killed after the framework's final commit but before saving it
- **THEN** the restart marks the item as done, without running the framework's command again

#### Scenario: Agent survived the loop
- **WHEN** the loop was killed and its builder is still running at the restart
- **THEN** that builder is ended before a new one starts in the workspace

#### Scenario: Lock left behind
- **WHEN** the lock names a process that no longer exists
- **THEN** the new run takes it over

#### Scenario: Retry without a new plan
- **WHEN** a plan was revised and approved, the item was parked later, and the person retries without changing the plan
- **THEN** the approved revision stays, and approval is not asked again

#### Scenario: Plan changed in two places
- **WHEN** the plan was revised on the item's branch and the person also committed a change to it
- **THEN** the item stays parked, and the message names both versions

#### Scenario: Plan corrected after an item was parked
- **WHEN** the person commits a corrected plan and retries the parked item
- **THEN** the item goes on with the corrected plan, and approval is asked again

#### Scenario: Task added on the branch
- **WHEN** the person adds an open task to the list on the branch of a parked item whose tasks were all done, and retries it
- **THEN** the changed plan needs approval again, and the task is built before the item is finalized

#### Scenario: Approval after the plan was corrected in the checkout
- **WHEN** an item waits for the person, who commits a corrected plan in the checkout and then approves, or closes a task
- **THEN** the corrected plan is taken over and approval is asked for that plan; the earlier one is not built

#### Scenario: Answer after the last round
- **WHEN** the person answers a question after the last build round and before the item is finalized
- **THEN** a fix round gets the answer before the item is finalized

#### Scenario: New tasks in a finished list
- **WHEN** the person adds a task to a list that was finished and merged, or that was complete before the loop started
- **THEN** the next run starts the item again; when the earlier branch is not merged yet, the run says so and exits with code 3

#### Scenario: Checkout that was not pulled
- **WHEN** an item is merged into the remote base, or the person says it is integrated, and the checkout still holds the old list or an earlier wording
- **THEN** the item stays done and is not built again

#### Scenario: Config corrected after an item was parked
- **WHEN** an item was parked because of a wrong framework command, and the person corrects the config and retries it
- **THEN** the next run uses the corrected command

#### Scenario: Item taken off the list
- **WHEN** the person narrows the list of items in the config, or deletes a plan that was not started
- **THEN** the next run does not build what is no longer listed

#### Scenario: Item that is already ticked
- **WHEN** an approved item has every task ticked before its first round
- **THEN** no builder starts, and the final checks and the review run

#### Scenario: Two loops on one project
- **WHEN** a second run is started while one is running
- **THEN** the second exits with an error that names the running process

### Requirement: Timeouts end the whole process tree
When a step exceeds its time limit, or the loop is stopped, the loop SHALL end that step's process and all its descendants. A step that ends normally SHALL NOT be held open by a descendant that keeps running.

#### Scenario: Child outlives its parent's limit
- **WHEN** a validator with a limit of 2 seconds has started a child that sleeps for 60 seconds
- **THEN** the step is reported as timed out within 10 seconds, and the child no longer runs
- **AND** the message says that waiting for a lock counts towards the limit

#### Scenario: Background helper after success
- **WHEN** a validator exits with code 0 and leaves a helper process running
- **THEN** the step passes at once, and the helper is left alone

### Requirement: Machine sleep is not working time
The loop SHALL leave out the time the machine was suspended when it applies time limits, and SHALL record that time separately.

#### Scenario: Laptop sleeps during a round
- **WHEN** a round with a limit of 60 minutes has run for 20 minutes and the machine then sleeps for 4 hours
- **THEN** the round still has about 40 minutes left when the machine wakes

### Requirement: Starting with or without an instruction
The skill SHALL build what the person names. Without an instruction it SHALL show the work that `autoloop detect` finds, in order, and ask for confirmation before it writes a config or starts a run. `detect` SHALL use no model and change nothing. In a project with an `openspec-roadmap` folder it SHALL derive order and dependencies from the roadmap's `needs` for changes that exist.

#### Scenario: Instruction given
- **WHEN** the person starts the skill with the names of two changes
- **THEN** only those are built, without asking what to build

#### Scenario: Changes on a roadmap
- **WHEN** the skill starts without an instruction, two changes exist, and one needs the other through a roadmap item without a change
- **THEN** `detect` lists the needed change first, records the dependency, and names the roadmap item that has no change

#### Scenario: Nothing found
- **WHEN** the project holds no plan with open work
- **THEN** `detect` says so, and the skill asks what to build

### Requirement: Order of the work is visible
`autoloop check` SHALL show the items in the order in which the loop takes them, and SHALL warn when several items of one plan source have neither an order nor dependencies.

#### Scenario: Order by accident
- **WHEN** three OpenSpec changes exist and the config has no order or dependencies
- **THEN** `autoloop check` lists them in the order used and warns that it is alphabetical

### Requirement: Commands start on Windows, macOS and Linux
The loop SHALL start every tool that the system's command search finds, including Windows `.cmd` launchers, and SHALL accept Windows paths in configured commands. Text from a plan SHALL NOT be interpreted by a shell.

#### Scenario: npm launcher on Windows
- **WHEN** a critic's command is `gemini` and Windows finds `gemini.cmd`
- **THEN** the critic starts and receives its prompt

#### Scenario: Backslashes in a command
- **WHEN** a configured command starts with `C:\Tools\py.exe`
- **THEN** exactly that program is started

#### Scenario: Agent installed as a Windows launcher
- **WHEN** the builder's command resolves to a `.cmd` file and its rules contain quotes, `&&` and several lines
- **THEN** the builder starts and receives those rules unchanged

#### Scenario: Item name with unsafe characters
- **WHEN** a plan item is named `x & calc` or `a/../b`
- **THEN** no command is run from that name, and `autoloop check` reports the name
