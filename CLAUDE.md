# Claude entry point for MDCS

The authoritative repository instructions are in [`AGENTS.md`](AGENTS.md).
Read and follow that file completely before planning or changing MDCS.

In particular, begin every material task with
[`docs/BUILD_STATUS.md`](docs/BUILD_STATUS.md) and
[`docs/ERROR_LEARNING.md`](docs/ERROR_LEARNING.md). End it by updating those
records when the capability state, verification result, deployment readiness,
blockers, or reusable lessons changed. This is the durable communication path
between Claude, Codex, and future sessions; chat history is not the handoff.

Keep each completed change deploy-ready, but do not push or deploy externally
unless the owner requested that external action. Never expose credentials or
send manuscript material to a provider without explicit authorization.
