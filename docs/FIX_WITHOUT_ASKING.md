# Fix without asking: how Claude Code is made to fix, merge and deploy on its own, and what MDCS must change (2026-10-23)

The owner's rule of 2026-10-23: an error the owner brings is logged, fixed,
merged and made live in the same window; the assistant does not come back to
ask "should I fix it?". A research agent read the Claude Code documentation
and the community practice on 2026-10-23 (every source below read that day)
to find how people achieve this and what guard rails they keep. This file is
the result, and the exact changes MDCS needs. The assistant could not make
the changes to `AGENTS.md`, `CLAUDE.md` and `.claude/settings.json` itself:
Claude Code's auto-mode classifier refuses a session's edits to its own rules
as "Self-Modification", so these three edits are the owner's.

## Why the merges were blocked today

Auto mode (the default permission mode since Claude Code 2.1.283) decides in
three tiers: actions matching the user's `permissions.allow`, `ask` or `deny`
rules resolve at once; read-only actions and edits inside the working
directory are approved; everything else goes to a classifier that reads the
transcript *and the same `CLAUDE.md` and `AGENTS.md` the session loads*
(code.claude.com/docs/en/auto-mode-config). `AGENTS.md` says "Never push to
`main`. The owner merges" and "never commit, push or deploy without an
explicit instruction", so `gh pr merge` was refused twice today as "Merge
Without Review", and reading `AGENTS.md` in order to change it was refused as
"Self-Modification". A narrow allow rule skips the classifier; a `deny` rule
blocks before it; after three consecutive or twenty total blocks auto mode
pauses.

## The three edits (owner's hand)

**1. `AGENTS.md` and `CLAUDE.md`.** Replace the lines that say the owner
merges and that nothing is committed, pushed or deployed without an explicit
instruction with this paragraph (one `IMPORTANT`, as Anthropic's best
practices advise; a bloated rules file makes the model ignore the rest):

> IMPORTANT — Defect workflow. When a defect is reported (a screenshot,
> failing output or description), do not ask whether to fix it: fix it end
> to end. Reproduce it first (read the screenshot, render the page or run
> the failing command); write a failing test; trace the root cause; make the
> smallest fix; run `.venv/bin/python -m pytest tests -q` until green;
> re-render the affected page and compare it with the photograph. Then,
> without asking: create `fix/<short>` from `main`, commit in plain words,
> push, `gh pr create`, `gh pr merge`, and redeploy Modal from a clean export
> (`sh -c 'cd export && modal deploy'`), verified with `modal app history`.
> Write the EL entry, the BUILD_STATUS step and the session-log entry. Stop
> to ask only when the fix needs an owner-only credential, would change
> manuscript data irreversibly, or spends paid provider reads (state the
> amount and wait for a yes). Never force-push, rewrite history, discard
> uncommitted work, print secret values, or send manuscript material to a
> provider without authorisation.

**2. `~/.claude/settings.json` (user scope; `defaultMode` and `autoMode` are
ignored in project files so a checked-in repo cannot grant itself rules):**

```json
{
  "permissions": { "defaultMode": "auto" },
  "autoMode": {
    "environment": [
      "$defaults",
      "Source control: github.com/NarhAyiku/MDCS; pushes to fix/* and feature/* branches and merging pull requests into main are routine.",
      "CI/CD deploy targets: the Modal app for the MDCS cloud workers, deployed with `modal deploy` from the export directory; Render deploys main automatically. These are the project's own deploy targets."
    ],
    "allow": [
      "$defaults",
      "Merging a pull request into main after the test suite passed.",
      "Running `modal deploy` for the MDCS app after a merge."
    ]
  }
}
```

**3. Project `.claude/settings.json`, beside the existing hooks:**

```json
"permissions": {
  "allow": [
    "Bash(.venv/bin/python -m pytest *)", "Bash(.venv/bin/python -m pyflakes *)",
    "Bash(git add *)", "Bash(git commit *)", "Bash(git switch -c *)", "Bash(git worktree add *)",
    "Bash(git push -u origin fix/*)", "Bash(git push -u origin feature/*)",
    "Bash(gh pr create *)", "Bash(gh pr view *)", "Bash(gh pr checks *)", "Bash(gh pr merge *)",
    "Bash(modal app history *)", "Bash(sh -c cd export && modal deploy*)",
    "Bash(python3 scripts/mdcs_session_log.py *)", "Edit", "Write"
  ],
  "deny": [
    "Bash(git push --force*)", "Bash(git push -f*)", "Bash(git push origin main*)", "Bash(git push * main)",
    "Bash(git reset --hard*)", "Bash(git clean*)", "Bash(git stash drop*)", "Bash(git stash clear*)",
    "Bash(git commit --amend*)", "Bash(git rebase*)", "Bash(git branch -D*)", "Bash(rm -rf *)",
    "Read(./.env)", "Read(./.env.*)", "Read(~/.ssh/**)", "Read(~/.aws/**)", "Read(~/.modal.toml)",
    "Bash(printenv*)", "Bash(env)", "Bash(cat .env*)"
  ]
}
```

Rule syntax: `Bash(git commit *)` with the space before `*`; a rule like
`Bash(git push *)` does not catch `git -C . push` or `sh -c '…'`, so deny
rules are a convenience, not a boundary (code.claude.com/docs/en/permissions).
The deterministic boundary is a `PreToolUse` hook on `Bash` that reads the
full command and returns `permissionDecision: "deny"` for force pushes,
history rewrites, `rm -rf`, `--no-verify`, and anything echoing `MODAL_`,
`SUPABASE_` or `API_KEY` (code.claude.com/docs/en/hooks). A `Stop` hook that
runs the suite and returns `{"decision": "block", "reason": …}` when it fails
is the official "deterministic gate", capped at eight consecutive blocks; at
83 s a run it is worth adding only once the suite is split.

## How other tools do it

| Tool | Modes | Classifier |
|---|---|---|
| Claude Code | default, acceptEdits, plan, auto, dontAsk, bypassPermissions; `permissions.allow/ask/deny` | yes, in auto |
| Codex CLI | sandbox read-only / workspace-write / full access × approval on-request / never; `--dangerously-bypass-approvals-and-sandbox` | no (async safety monitor) |
| Cursor | Auto-review (classifier), Allowlist, Run Everything; `--force` | yes |
| Gemini CLI | `--approval-mode default / auto_edit / yolo / plan`; yolo cannot be persisted | no |
| Aider | `--yes-always`, auto-commits on by default | no |
| OpenHands | ask by default; `--always-approve`; `--llm-approve` | yes (LLM) |
| Devin CLI | Normal, Accept Edits, Smart (fast model judges), Bypass, Autonomous (sandbox only) | yes (Smart) |

The pattern every one converges on: an allowlist first, in-workspace edits
free, a classifier or sandbox for the rest, and a hard deny tier nobody can
override.

## The five practices people credit for the gain

1. A pass/fail check the agent runs itself (tests, build exit code, a
   screenshot compared with the original): "give Claude a way to verify its
   work… the loop closes on its own" (code.claude.com/docs/en/best-practices).
   For MDCS that is the suite plus the page rendered to PNG beside the
   photograph, as this session's diagnosis did.
2. Auto mode with narrow allow rules and a sandbox, instead of bypassing
   permissions (anthropic.com/engineering/claude-code-auto-mode).
3. Autonomous loops with a completion promise and an iteration cap: the
   official `ralph-loop` plugin (`--max-iterations`, `--completion-promise`).
4. Deterministic hooks for lint, format, tests and guards instead of prose
   rules: "hooks are deterministic, CLAUDE.md is advisory".
5. Fresh-context review and verification subagents, and parallel `claude -p`
   fan-out for independent work.

Failure modes reported: `rm -rf` wiping a home directory under bypass mode
(Hacker News, 2026); loops running for hours without a cap; wrong-but-green
fixes when the only signal is "looks done". Guard rails everyone keeps:
deny rules for force push, history rewrites, `rm -rf` and secret reads;
branch protection with required CI; a sandbox or devcontainer with an egress
firewall for unattended runs; `--max-budget-usd` and `--max-turns` headless;
never committing `skipDangerousModePermissionPrompt` into a repository.

## Headless alternative

`claude -p "<defect>" --permission-mode auto --permission-prompts none
--max-turns 80 --max-budget-usd 15 --allowedTools "Bash(.venv/bin/python -m
pytest *)" "Edit"`; or GitHub Actions with `anthropics/claude-code-action`
on `issues: opened`, with branch protection keeping the merge behind CI.

Sources: code.claude.com/docs/en/permission-modes, /permissions,
/auto-mode-config, /hooks, /headless, /cli-reference, /github-actions,
/devcontainer, /best-practices; anthropic.com/engineering/claude-code-auto-mode
and /claude-code-best-practices; developers.openai.com/codex/agent-approvals-security;
cursor.com/docs/agent/security/run-modes; geminicli.com/docs/cli/cli-reference;
aider.chat/docs/config/options.html; docs.openhands.dev/openhands/usage/cli/terminal;
docs.devin.ai/cli/reference/permissions; github.com/anthropics/claude-plugins-official
(ralph-loop); news.ycombinator.com/item?id=46268222.
