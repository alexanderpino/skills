# The Order Check in Depth

Read this for the first check of a roadmap, or when the user asks for more than the daily check. Both checks here cost many times what a daily check does, so neither runs on a schedule. Read `ordering.md` first: it holds the test for a need, the critic, applying, the record and the report.

## Contents

- The wide check
- The full check
- The standards behind this

## The wide check

It reads what most of the roadmap waits for: at most 15 changed items, 15 needs behind chokepoints and 10 next items. On a roadmap of hundreds it takes about ten minutes.

1. Read `roadmap/_order.md`. If there is none, this is a first check: leave out step 5.
2. Run `order.mjs --due --top 15` and `order.mjs`, and `roadmap.mjs check`, which reports cycles and unknown ids that `order.mjs` does not judge. On a `Warning:` line from `order.mjs`, run it once more. If the warning stays, finished work may be missing from the facts: leave out proposals that depend on whether an item is done.
3. Start the proposals file, outside the repository, with what a successor would need: the `HEAD` you run on, the findings of `check`, a warning that stayed, whether this is a first check, and later what you did not judge.
4. Judge needs, opening the items and the code they name. Skip a need that `_order.md` already lists, whatever the verdict.
   - **Changed:** the items `--due` shows, as in "The daily check".
   - **Chokepoints:** up to 15 needs in all, from the top chokepoints down (`order.mjs --json --top 20`), passing over chokepoints whose needs are all judged. If the top 20 leave fewer than 15 needs to judge, raise `--top` until there are 15 or the list ends. Take the first two items in the `through` list of each: do they really need it? The number with each is what removing that one need would free. If the two together free less than half of the items waiting, several items hold the rest in parallel and removing one frees almost nothing: judge the whole `through` list.
   - **Stuck:** an item that needs a dropped or parked one cannot start. Propose the item that delivers the same thing now, or removing the need if it fails the test, or else leave it to the user, who can resume a parked item.
   - **Missing:** for the first ten items under "Next", what do the Outcome, the Proof or the code to be changed use that does not exist yet and is not among the needs? If an open item delivers it, propose that need. If none does, propose the missing foundation as a new `idea` item, needed by every item you found that uses it. Skip an item listed under "Nothing missing" in `_order.md`.
5. List the changes archived since the commit in the record with `git diff --name-only <commit> -- openspec/changes/archive` and read their proposals. Did building them show a missing need or foundation?
6. Add each proposal to the file: the change (`needs <id> --add|--remove <dep>`, or a new `idea` item with its needs), the case it rests on (mandatory, rework, or none), what lies behind a need that goes, the evidence (`path:line`, or the sentence of the item), and how many items it frees or holds.

Continue with the critic, applying, the record and the report in `ordering.md`. If the critic agrees to more than two proposals about chokepoints or next items, the order is wrong in more places than this check reads: say so in the report and recommend another wide check or a full one. Do not start a second round yourself.

Done when: every item from steps 4 and 5 has a verdict in the record or is named in the report as not judged, and each proposal has its evidence.

## The full check

The wide check looks for missing foundations only behind the next ten items, so one that later items need stays hidden until they come near. A full check finds those. It reads every open item and takes far longer, so it runs only when the user agrees.

1. Do steps 1 to 3 of the wide check. Needs under "Judged" are judged again only if they are unsettled or their item changed.
2. Divide the open items over mid-tier agents, by milestone or track, at most 60 each. If you cannot start agents, write the division to a file, return only its path and the number of groups, and stop: the orchestrator starts them and gives a new agent the paths of their results.
3. Each agent judges all needs of its items and looks for missing ones, as in step 4 of the wide check without the limits. It writes its proposals to a file, and below them what its items introduce or use that does not exist yet (a format, a registry, an interface, a stage of a pipeline): one line per thing, with the item ids and "introduces" or "uses".
4. Have one agent on the strongest model available combine the lists; it reads the lists and the items they name, not the whole roadmap. If one open item introduces a thing, propose that item as a need of each item that uses it. If several introduce it, or items use it and none introduces it, it is a hidden foundation: propose an item of its own, needed by all of them.
5. Continue with the critic, applying, the record and the report.

Done when: every open item has been judged by one agent, and each thing in the combined list is introduced by one item that its users need, or has a proposal.

## The standards behind this

The rules come from project scheduling, where ordering work by its dependencies is settled practice. Use their terms in proposals, so that a reader can look them up.

| Rule here | Source |
| --- | --- |
| A need is a mandatory dependency, or a discretionary one that prevents rework and says so | PMBOK Guide 2000, 6.2 (later editions keep the distinction in other words): mandatory dependencies ("hard logic") are "inherent in the nature of the work"; discretionary ones "should be used with care (and fully documented) since they may limit later scheduling options". GAO calls these engineering and preferential logic. This skill is stricter: it keeps other discretionary dependencies out of `needs` |
| Place an item in both directions, and justify one that has neither | GAO Schedule Assessment Guide (GAO-16-89G), best practice 2, which is stricter: an activity that misses either its predecessor or its successor "must be clearly justified". A roadmap has many true starting points and end products, so only an item with neither needs a reason here |
| Check the order after changes, and record what changed in it. The daily check looks only at the part that changed | GAO, best practice 9: the structure is "examined after each update", with a narrative of the changes in network logic |
| The user owns the priorities, an agent may do the ordering | Scrum Guide 2020: the Product Owner may delegate ordering the Product Backlog and "remains accountable" |

Not from a standard, but working limits of this skill: the number of items per check, the thresholds, and the critic. Change them when a roadmap needs it; keep the rules in the table.

Two things the standards offer are left out on purpose. GAO also asks to remove redundant links (A needs C while A needs B and B needs C); leave those, because the direct need is what remains correct when the link through B turns out to be wrong. WSJF (SAFe: cost of delay divided by job size) needs a value estimate per item, which roadmap items do not have; the order of `config.milestones` carries the user's value instead. Apply WSJF only if the user asks and supplies the estimates.
