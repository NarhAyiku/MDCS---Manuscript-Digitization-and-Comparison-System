# Claude entry point for MDCS

The authoritative repository instructions are in [`AGENTS.md`](AGENTS.md).
Read and follow that file completely before planning or changing MDCS.

In particular, begin every material task by reading the shared session log —
`python3 scripts/mdcs_session_log.py brief` over
[`docs/SESSION_LOG.md`](docs/SESSION_LOG.md) — then *Work in flight* at the top
of [`docs/BUILD_STATUS.md`](docs/BUILD_STATUS.md), then a search of the records
for the task in hand (`python3 scripts/mdcs_session_log.py find "words"`),
which brings up the entries of
[`docs/ERROR_LEARNING.md`](docs/ERROR_LEARNING.md) that matter instead of all
of it. End it by appending a session-log entry, and by updating the other two
records when the capability
state, verification result, deployment readiness, blockers, or reusable lessons
changed. This is the durable communication path between Claude, Codex, and
future sessions; chat history is not the handoff.

When a session resumes after a break — a dropped connection, a lost context
window — log what had already been done *before* starting the new request. A
`SessionStart` hook in `.claude/settings.json` puts the log's newest entries and
the current repository state in front of you at every start and resume.

Keep each completed change deploy-ready, but do not push or deploy externally
unless the owner requested that external action. Never expose credentials or
send manuscript material to a provider without explicit authorization.
