# MDCS Continuity Protocol

These instructions apply to the entire repository. Their purpose is to keep
the project state, mistakes, and lessons available across context windows and
across Codex and Claude sessions.

## Shared-agent handoff

- `AGENTS.md` is the common working agreement. `CLAUDE.md` points Claude back
  here so both assistants inherit the same rules.
- Do not rely on chat memory to brief the other assistant. Put durable current
  state in `docs/BUILD_STATUS.md`, reusable failures in
  `docs/ERROR_LEARNING.md`, and what happened when in
  `docs/SESSION_LOG.md` before handing work over.
- Preserve uncommitted work unless its ownership and scope are clear. Record
  overlapping or unfinished changes in the build-status handoff instead of
  silently replacing them.
- The owner wants every completed change to remain ready for a live deploy.
  “Deploy-ready” means the canonical suite passes, relevant startup/container
  checks pass, deployment configuration and docs match the code, and no secret
  or manuscript artifact is staged. It does not authorize a push or external
  deployment unless the owner requested that action.

## The session log

`docs/SESSION_LOG.md` is the shared timeline. `BUILD_STATUS.md` says what the
system is, `ERROR_LEARNING.md` says what went wrong, and the session log says
what happened, session by session, so that no context window has to guess what
the previous one did. Claude and Codex both write in it, newest entry first.

- **Read it first**, with `python3 scripts/mdcs_session_log.py brief`. That
  prints the newest entries alongside the branch, commit and working-tree state
  read from git, and warns when commits landed after the newest entry — that is
  work nobody logged.
- **When it warns, sweep**, with `python3 scripts/mdcs_session_log.py sweep`.
  It names the commits and the uncommitted paths no entry accounts for, with
  their ages, so an inherited repository is read rather than guessed at.
- **Write an entry at the end of every session.** Read back over the whole
  session before writing it, and record what was actually done, what was
  verified with which command, and what was left open.
- **Write an entry when a session resumes after a break** — a dropped
  connection, a lost context window, a machine that went to sleep. Do it
  *before* starting the new request: sweep the context window and the
  repository for what had been done up to the break, including work that was in
  flight, and log that first. The rule exists because an interrupted session is
  exactly the one whose work is otherwise lost.
- Write it with `python3 scripts/mdcs_session_log.py append`, which stamps the
  entry with git's own account of the repository rather than a remembered one
  and locks the file while it writes. `docs/SESSION_LOG.md` carries the full
  usage.

The log is a timeline, not a report. Detail belongs in the other two files; an
entry may point at them.

## When another window is working too

Two or more windows are routinely open on this repository — a Claude session
and a Codex session, or two of either. Neither can see the other's context.

- The brief names files changed in the last twenty minutes. Treat those as
  held by somebody else: read them, but ask before editing them, and do not
  commit them as part of your own task.
- Describe another window's work as theirs when you log it. An entry that
  claims work it did not do is worse than no entry, because the next window
  believes it.
- A `SessionEnd` hook runs `mdcs_session_log.py autolog`, which writes a
  machine entry if the repository moved and nothing described it. It is the
  floor under a window that dies before it can write — not permission to skip
  writing. Replace an inherited machine entry with a real account.

## Start every material task here

Before planning or changing the app:

1. Read the session log brief, then `docs/BUILD_STATUS.md`.
2. Read `docs/ERROR_LEARNING.md`.
3. Inspect the relevant source and tests. Repository evidence overrides the
   docs when they disagree.
4. Check the active Python environment before interpreting a failed test. The
   canonical environment is `.venv/`, and the canonical test command is:

   ```bash
   .venv/bin/python -m pytest tests -q
   ```

5. Treat statuses in the docs as observations from their stated verification
   date, not permanent facts.

## Close every material task with a handoff

Before declaring work complete:

- Append an entry to `docs/SESSION_LOG.md` saying what this session did,
  verified, and left open.
- Update `docs/BUILD_STATUS.md` when capabilities, dependencies, environment
  wiring, test results, blockers, priorities, or the active pilot state changed.
- Append a new entry to `docs/ERROR_LEARNING.md` when the work exposed a
  reusable failure or lesson.
- Record the exact verification command and result. Do not write “tests pass”
  without a command and count.
- Distinguish implemented behavior from proposed work and from behavior that
  exists but has not been tested against real manuscript pages.
- If the docs were stale, correct them in the same task.
- Run the canonical suite and any focused checks needed by the change. If the
  suite is not green, do not call the branch deploy-ready; record the exact
  blocker and preserve enough evidence for the next assistant.
- For a release-facing change, also verify the app startup or container path
  in proportion to risk and state explicitly whether a live deployment was
  performed, merely prepared, or not attempted.
- Check `git status` before handoff. Never stage, commit, push, or deploy
  unrelated user/agent changes as though they belong to the current task.

A material task is not fully handed off until these records describe the state
the next context window will inherit.

## What belongs in the error-learning ledger

Add an entry for:

- a failed test, runtime bug, or dependency/environment mismatch;
- a security or privacy weakness;
- a misleading metric or invalid product assumption;
- an external-provider failure with a reusable lesson;
- a real manuscript example that reveals a quality limitation;
- a design choice required to prevent silent text corruption; or
- a repeated manual recovery step that should become automation.

Do not add routine commands, duplicated observations, or speculation without
evidence. Keep old entries append-only. Resolve or supersede them with a dated
follow-up instead of deleting history.

## Evidence and safety rules

- Never print, copy, log, commit, or document API-key values. It is acceptable
  to record a variable name and whether it is present.
- Do not send a manuscript image or text to an external API unless the user
  explicitly authorizes that data transfer for the task.
- Keep machine-suggested reconstructed wording separate from visible
  transcription until a reviewer explicitly accepts it.
- OCR/provider confidence is not transcription accuracy. Accuracy claims need
  human ground truth and a reproducible metric such as CER or WER.
- Source files, persisted artifacts, and tests are primary evidence. Label
  untested expectations as proposed or unverified.
