# skill-guard

A Claude Code hook that blocks an agent skill if its files changed since you approved it.

![Approving a skill, changing one of its scripts, and skill-guard blocking it](docs/demo.gif)

A skill is a folder of instructions and scripts that your agent follows and runs. You might read one before you install it, but an update can replace any file in it later. In December 2026, a skill on skills.sh [passed three security audits minutes before malware was added to it](https://venturebeat.com/ai/vercel-still-showed-three-passing-security-audits-for-an-ai-agent-skill-nearly-five-hours-after-malware-was-added).

skill-guard remembers a hash of every file in the skills you approve. If anything is different the next time a skill is used, it is blocked before it loads, and you see which files changed. No model is called to decide.

## Install

    claude plugin install skill-guard --marketplace htank898/skill-guard

Or use it as a plain hook, without the plugin:

1. Drag [`hooks/skill-guard`](hooks/skill-guard) into your project's `.claude/hooks`. All its scripts are inside.
2. Copy [`settings.json`](settings.json) into `.claude`, or add its entries under `"hooks"` to the one you have.
3. Copy `approve` from `hooks/skill-guard/skills` to `.claude/skills`.

The command is then `/approve` instead of `/skill-guard:approve`. Use one or the other, not both.

It needs Claude Code 2.1.295 or later and Python 3.9 or later, with no packages.

## Use

| Type | To |
| --- | --- |
| `/skill-guard:approve deploy` | approve one skill as its files are now |
| `/skill-guard:approve all` | approve every skill, command and plugin found here |
| `/skill-guard:approve` | list what is approved, changed or not approved |

The hook answers these itself, so the reply appears after "Operation stopped by hook". Claude can't approve a skill with this command, only a person typing it can.

Skills you never approved work as before.

## What it checks

- **Every use of an approved skill**, whether Claude uses it or you type its name. The check runs before any command inside the skill.
- **Every file in the folder**, including `node_modules`. Links are followed, so a link pointed somewhere else counts as a change.
- **Copycats.** If a second skill turns up with an approved name, it is blocked until you approve that one too.
- **Its own records.** You are asked before Claude edits the list of approvals.

It covers personal, project and claude.ai skills, files in `.claude/commands`, and installed plugins. A plugin is approved whole, because its skills can run anything in it, so updating a plugin means approving it again.

## Limits

- It tells you that a skill changed, not whether it is safe. Read a skill before you approve it.
- Claude can still open a skill's files directly, and an agent with a shell can get around any hook.
- A skill preloaded into a subagent through the agent's `skills` list is not checked, because no hook runs for it.
- Files are checked when the skill is used. A script changed after that, in the same session, is caught the next time.
- `__pycache__`, `.git` and `.DS_Store` are ignored. A skill that saves files in its own folder will need approving again.
- Plugins loaded with `--plugin-dir`, and skills from `--add-dir` folders outside the project, are not checked.

## Tests

    python -m pytest tests

## More

skill-guard is one of the hooks in [context-engineering-tools](https://github.com/htank898/context-engineering-tools). MIT licensed.
