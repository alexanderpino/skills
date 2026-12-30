# Build loop review

## ADDED Requirements

### Requirement: Critics receive every change
Each critic assigned to an item SHALL receive the item's plan documents and the complete diff between its base and its last commit, in as many calls as their size needs. The loop SHALL finish an item only when every assigned critic has successfully answered for every part. A final commit made by the framework's own command MAY be left out if it touches only the paths configured for it.

#### Scenario: Change larger than one call
- **WHEN** the diff is four times the size of one call
- **THEN** the critic is called for each part, and each call lists all changed files

#### Scenario: Fault at the end of a large file
- **WHEN** a changed file has 3,000 lines and the change is at line 2,900
- **THEN** a critic call contains that line

#### Scenario: Repository settings that hide a file
- **WHEN** the change adds a `.gitattributes` that marks `*.py` as not to be shown in diffs
- **THEN** the critics still receive the changed lines of every `.py` file

#### Scenario: End of a long plan document
- **WHEN** a plan is reviewed and its design is longer than one call
- **THEN** a critic call contains the last line of that design

#### Scenario: Framework commit touches code
- **WHEN** the framework's final command changes a file outside its configured paths
- **THEN** the item is parked and not finished

#### Scenario: One part fails
- **WHEN** one of four calls gives no usable answer
- **THEN** the item is not done, and only that part is asked again

#### Scenario: Files that cannot be reviewed as text
- **WHEN** the change contains a binary file, or a file the project excludes from review
- **THEN** each call names it as not reviewed, and the report lists it

### Requirement: Protected content stays local
The loop SHALL NOT put the content of a path in `deny_paths` into a prompt, and SHALL refuse a builder's direct access to it. Names SHALL be compared without regard to case where the file system does so. A change to such a path SHALL stop the item.

#### Scenario: Protected file changed
- **WHEN** the diff contains `config/.env`
- **THEN** no critic is called, and the item is parked with the path's name but not its content

#### Scenario: Different spelling on Windows
- **WHEN** `deny_paths` holds `**/.env` and a builder on Windows opens `Config/.ENV`
- **THEN** the access is refused

### Requirement: Later reviews cover what is new
After a fix, a critic SHALL receive its open findings and the changes since the commit it last reviewed. A blocking finding SHALL stay open until the critic that raised it reports it as resolved or withdrawn.

#### Scenario: Fix after a blocking finding
- **WHEN** a critic blocked at commit A and the fix is commit B
- **THEN** its next call contains the finding and the diff from A to B

#### Scenario: Branch was rebased
- **WHEN** the item's branch is rebased after a review
- **THEN** the whole change is reviewed again

#### Scenario: Moved base merged in
- **WHEN** the loop merges a moved base into the item's branch after a review, and the item's own changes stay the same in all files but one
- **THEN** the critics receive only that file again, and nothing of what others changed in the base

#### Scenario: Finding resolved in one of two parts
- **WHEN** a later review has two parts, the first reports the finding as resolved and the second does not mention it
- **THEN** the finding is closed

#### Scenario: Critic keeps failing
- **WHEN** a critic gives no usable answer for a part as often as configured
- **THEN** the item is parked, and is never treated as reviewed

#### Scenario: Finding not mentioned
- **WHEN** the next answer says nothing about an open blocking finding
- **THEN** the finding stays open

### Requirement: Review level follows from facts
The loop SHALL choose the level light, normal or heavy from configured rules on changed paths, added lines, changed files and marks in the plan. It SHALL compute the level for the plan and again for the finished code. The highest matching level SHALL apply.

#### Scenario: Small change on a sensitive path
- **WHEN** a change of 12 lines touches a path listed under heavy
- **THEN** the level is heavy

#### Scenario: Code turns out heavier than the plan
- **WHEN** a plan was reviewed as normal and the code matches heavy
- **THEN** the code is reviewed at heavy, and critics who did not see the plan receive it too

#### Scenario: Agent asks for a different level
- **WHEN** a critic asks for a higher level
- **THEN** the level is raised
- **WHEN** a critic asks for a lower level
- **THEN** the level stays the same, and the request is recorded

#### Scenario: Person lowers a level
- **WHEN** the person sets an item to light with a reason
- **THEN** that level applies, and the reason is recorded

### Requirement: Heavy review can require different providers
A level SHALL set the number of critics and whether they must come from different providers. Critics SHALL NOT see each other's answers, earlier scores or the pass score.

#### Scenario: Too few providers configured
- **WHEN** a level requires two providers and the config has critics from one
- **THEN** `autoloop check` exits with an error that names the level

#### Scenario: Provider unavailable
- **WHEN** one of two required providers cannot be reached
- **THEN** the item waits for it, and is not finished on one review
- **AND** the run goes on with the next item that does not depend on it

### Requirement: Findings are not averaged
An item SHALL pass review only when no critic has an open blocking finding and, for a plan with a pass score, every critic's own score reaches it.

#### Scenario: Different scores
- **WHEN** the pass score is 9 and two critics give 10 and 7
- **THEN** the plan does not pass

#### Scenario: High score with a blocking finding
- **WHEN** a critic gives 9.5 and one blocking finding
- **THEN** the plan does not pass

### Requirement: Plan approval is a project setting
Before the first build round of an item, its plan SHALL be approved in the configured way: `ask` waits for the person, `critic` needs a passed review, `auto` needs neither. Without a setting, `ask` SHALL apply.

#### Scenario: New project
- **WHEN** no approval setting exists and an item is ready to build
- **THEN** the item waits, a request appears in the inbox, and no builder starts for it
- **AND** the run goes on with the next item that does not depend on it

#### Scenario: Person rejects a plan
- **WHEN** the person rejects a plan with a reason
- **THEN** the plan is revised with that reason, and approval is asked again

#### Scenario: Plan revised before building
- **WHEN** a revised plan is approved
- **THEN** the revision is committed, and the first build round is not refused because of it

#### Scenario: Item without a task list
- **WHEN** an item has no task list yet
- **THEN** the list is written first, and approval covers it

#### Scenario: Plan rejected by critics too often
- **WHEN** a plan has not passed after the configured number of review rounds
- **THEN** the item waits for the person, with the open findings

#### Scenario: Plan changes after approval
- **WHEN** a plan document changes after approval, apart from ticked tasks
- **THEN** the approval no longer counts, and the plan is approved again before the next build round

### Requirement: The project's policy covers every agent action
The loop's permission policy SHALL apply to every tool call of a builder, including calls that the person's or project's own agent settings would allow.

#### Scenario: Conflicting allow rule
- **WHEN** the person's Claude settings allow `git push` and the loop's policy denies it
- **THEN** a builder's `git push` is refused and recorded

#### Scenario: Project hook asks for a person
- **WHEN** the loop's policy allows a command and a hook of the project answers `ask`
- **THEN** the command does not run, one inbox entry is made, and the round goes on

#### Scenario: Project hook refuses
- **WHEN** the loop's policy allows a command and a hook of the project answers `deny`
- **THEN** the command does not run

#### Scenario: Project hook ends the call
- **WHEN** a hook of the project answers `defer` and the builder's session ends
- **THEN** it counts as a round, and the inbox names the command

#### Scenario: Policy check breaks
- **WHEN** the policy check crashes or gives no answer in time
- **THEN** the call is refused

#### Scenario: Reading and searching
- **WHEN** a builder runs `grep` without a redirect and the project's config does not list it
- **THEN** the call runs, and no inbox entry is made

#### Scenario: Read-only command that writes or starts something
- **WHEN** a builder runs `git diff --output=../x`, `rg --pre prog x` or `find . -delete`
- **THEN** the call is refused, even if the project allows `git diff*`

#### Scenario: Reading outside the project
- **WHEN** a builder runs `cat ~/.ssh/id_rsa`, and the person's Claude settings allow `cat`
- **THEN** the call is refused

### Requirement: Agents cannot loosen the rules
The loop SHALL use the config as it was when the run started and SHALL NOT let an agent change it. A changed config SHALL apply only from the next run, and the change SHALL be recorded.

#### Scenario: Config edited during a run
- **WHEN** the approval setting changes from `ask` to `auto` during a run
- **THEN** the running loop still asks
