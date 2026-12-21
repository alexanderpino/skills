# Checkpoint

`{{checkpoint}}` holds the work in progress. The file is the memory; the
conversation is not, and it is gone after a compaction, a crash or `/clear`.

- **Read it first** in a new session and after a compaction.
- **Update it** when a decision is made, a step of a workflow ends, or work is handed to another role. Appending to it needs no approval.
- **Keep in it:** the task and its workflow, the step reached, decisions made and by whom, files changed, the next action, and open questions.
- **Clear it** when the task is done.

The session-start hook prints the first lines of the file. Its folder is not
committed.
