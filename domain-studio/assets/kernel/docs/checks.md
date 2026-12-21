# Writing a check

For anyone writing or changing a workflow, a gate or a hook in this studio.

A step that could not run must not look like a step that ran and found nothing.
The reader cannot tell the two apart, and believes the one that lets work go on.

- **Every verdict has a "could not look" value: `{{not_assessed}}`.** The output says which input was missing. It ranks above the passing verdict, because nothing was established, and below the failing ones, because a known problem is more use than an unknown.
- **A missing setting takes the strict branch.** Before giving a key a default, check which workflow writes it. A key nothing writes takes its default on every project.
- **A skipped step says so in the output**, by name and with the reason: wrong variant, missing input, a setting that turned it off.
- **Facts come from the repository or a saved source.** Where neither has the fact, write `NOT SOURCEABLE: <what>` and count it against the verdict.
- **Scripts report what they saw; workflows judge.** A script that scores will sooner or later contradict a setting it cannot see.
- **Zero items checked is a failure.** Print how many items each check looked at.
