# Researching the profession

The roster mirrors how professional companies in the field are staffed. A role
exists in the studio because the job exists in such companies, with evidence;
it is named, placed and given its duties the way the profession does it. Roles
you would invent from the shape of the code are the failure this step prevents.

## 1. Fix the organisation to mirror

From the frame: the kind of company, its size and its quality bar. State it in
one line before searching, for example "a mid-size studio shipping a
multi-platform product", and keep every source to that line. Staffing differs
more between sizes than between companies.

## 2. Collect evidence, best source first

| Source | What it gives | `basis` |
|---|---|---|
| The user's own organisation: org chart, job descriptions, team pages | The roles this project really has | `user` or `repo` |
| Occupational and skills frameworks (ESCO, O*NET, SFIA, and the field's own professional bodies) | Stable job definitions and duties | `source:<path>` |
| Job postings from several employers of the chosen kind | Current titles, duties, tools, who the job reports to | `source:<path>` |
| Credits, mastheads and colophons of shipped work | The departments and the titles inside each | `source:<path>` |
| Practitioner writing: post-mortems, conference talks, published career ladders and handbooks | How the roles work together, where they clash | `source:<path>` |
| What the model knows | A lead to check | `model` |

Search for each discipline separately: "<discipline> job description", the
field's credit conventions, published career ladders. A role counts as sourced
when two sources from different publishers, neither citing the other, show the
job for the organisation fixed in step 1, with matching duties. With one source, or none, its basis is `model` and the hand-over lists
it.

With no search or fetch tool, ask the user for documents or links. Whatever is
left is `model`. Say at hand-over how many roles that is.

## 3. Save what you found

One file per source in `docs/reference/roles/`, so the roster can be checked and
redone later:

```markdown
# <source title>
- URL: <url>            - Retrieved: <date>      - Kind: job posting | framework | credits | …
- Organisation: <kind and size it describes>

## Roles
| Job title | Department | Reports to | Responsibilities (as stated) | Tools and knowledge named |
```

Copy duties as the source states them. Your own reading goes in the inventory,
not in the source file.

## 4. Build the role inventory

One table for the user to read, before any spec row is written:

| Job title | Department | Reports to | Decides | Produces | Sources |

- **Collapse seniority, keep authority.** Junior, mid and senior of one job are one role. A lead and a practitioner are two, because the lead assigns and approves.
- **Keep the profession's words.** The title, the department name and the reporting line as the sources give them. Where sources differ, take the organisation fixed in step 1 and note the other form.
- **Show the whole company.** Walk the organisation department by department, support functions included, and check the list against the credits or org charts you saved: a department in a source and absent from the inventory is a gap.

## 5. Turn roles into agents

The studio staffs the whole company. Every function in the inventory becomes an
agent, including the ones far from the product: production and planning,
quality, release, marketing, community, support, legal, finance, people. A
function with no folder yet gets one: an area for its documents and at least one
artefact it is accountable for, so it has work here.

The exceptions are few, and each is recorded:

| The role | Becomes |
|---|---|
| Does work only a person or a device can do (a tester with hardware, a performer, a negotiator) | Still an agent for the part done on paper: planning, briefs, analysing results. The physical part is an input the user supplies, named in the workflow that needs it |
| Shares decisions, places and knowledge with another role | Merged into that role; the inventory keeps both titles |
| Exists only for one variant (a specialist in one platform or toolkit) | An agent with `when`, so it steps aside on the others |
| The user says to leave out | An `[[omitted]]` row with the title and the user's reason. Leave a function out only on the user's word, by name |

Then for each agent row in the spec:

- `name`: the job title in kebab-case. `title`: the title as the profession writes it.
- `department`, `reports_to`, `tier`: the reporting line from the inventory. Tier 1 reports to the user and settles one kind of conflict (`decides`); companies usually separate what is made, how it is built and when it ships.
- `basis`: `user`, `repo`, `source:docs/reference/roles/<file>.md`, or `model`.
- `description`: what the role owns and when to call it. This line is loaded in every session; keep it to one sentence.

The step is done when every department of the mirrored company has a saved
source, every function in the inventory is an agent, a merge or an `[[omitted]]`
row, and the user has read the inventory.
