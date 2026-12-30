#!/usr/bin/env python3
"""Claude Code hook: a skill you approved is blocked once its files are different.

  PreToolUse  Skill             blocks a changed skill when Claude uses it
  UserPromptExpansion           blocks a changed skill when you type it, and answers the approve command
  PreToolUse  Write|Edit|Bash   asks a person before the approvals are changed

Both run before the skill is loaded, so before any command inside it. Skills you never approved are left alone."""
import json
import os
import pathlib
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import skills  # noqa: E402

# A plugin's commands carry its name in front. A plain hook's do not.
APPROVE = "skill-guard:approve" if os.environ.get("CLAUDE_PLUGIN_ROOT") else "approve"
SHOWN = 10


class BadApprovals(Exception):
    pass


# ---- approvals

def approvals_file():
    data = os.environ.get("CLAUDE_PLUGIN_DATA")
    return (pathlib.Path(data) if data else skills.config() / "skill-guard") / "approved.json"


def load():
    try:
        approved = json.loads(approvals_file().read_text(encoding="utf-8"))
        if all(isinstance(files, dict) for files in approved.values()):
            return approved
    except FileNotFoundError:
        return {}
    except (ValueError, AttributeError):
        pass
    raise BadApprovals(f"The list of approved skills can't be read: {approvals_file()}. Fix or delete it, then approve your skills again.")


def save(approved):
    path = approvals_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(f".{os.getpid()}")
    part.write_text(json.dumps(approved, indent=1), encoding="utf-8")
    part.replace(path)


def changes(old, new):
    lines = [f"changed: {f}" for f in sorted(old.keys() & new.keys()) if old[f] != new[f]]
    lines += [f"added: {f}" for f in sorted(new.keys() - old.keys())]
    lines += [f"removed: {f}" for f in sorted(old.keys() - new.keys())]
    return lines


def listed(lines):
    text = "\n".join("- " + line for line in lines[:SHOWN])
    return text + (f"\n- and {len(lines) - SHOWN} more" if len(lines) > SHOWN else "")


# ---- events

def elsewhere(approved, project):
    """Approved skills deeper in this project, which can be used without their folder in front of the name."""
    return [skills.folder_unit(key) for key in approved if pathlib.Path(key).is_relative_to(project) and os.path.isdir(key)]


def problem(name, cwd, project):
    """Why this skill may not run, or None."""
    approved = load()
    units = skills.find(name, cwd, project)
    units += [u for u in elsewhere(approved, project) if name in u.names and u.key not in {x.key for x in units}]
    if not any(u.key in approved for u in units):
        return None
    for unit in units:
        if unit.key not in approved:
            return (f"skill-guard blocked {name}. You approved a skill with this name, but there is now another one at {unit.path}.\n"
                    f"If you want both, look at it and then type: /{APPROVE} {unit.path}")
        found = changes(approved[unit.key], unit.files())
        if found:
            what = "its plugin has" if unit.key.startswith("plugin ") else "it has"
            return (f"skill-guard blocked {name}, because {what} changed since you approved it.\n{listed(found)}\n"
                    f"The files are in {unit.path}. If you expected this, look at them and then type: /{APPROVE} {name}")
    return None


def approve(wanted, cwd, project):
    """Only reached when a person types the command. Returns what to tell them."""
    approved = load()
    if not wanted:
        return status(approved, cwd, project)
    if wanted == "all":
        units = skills.everything(cwd, project)
    else:
        wanted = wanted.removeprefix("/")
        units = skills.find(wanted, cwd, project) or [u for u in skills.plugins(project) if wanted in u.names]
        if not units:
            folder = next((p for p in (cwd / pathlib.Path(wanted).expanduser(), pathlib.Path("/" + wanted)) if (p / "SKILL.md").is_file()), None)
            units = [skills.folder_unit(folder)] if folder else []
            known = [u.key for u in skills.everything(cwd, project)]
            if units and units[0].key not in known and not units[0].path.is_relative_to(project):
                return f"skill-guard: {units[0].path} is outside this project and your own skills, so it can't be checked here. Nothing was approved."
    if not units:
        return f"skill-guard: no skill called {wanted} was found, so nothing was approved. For a skill deeper in this project, give its folder."
    lines = []
    for unit in units:
        files = unit.files()
        if unit.key in approved:
            count = len(changes(approved[unit.key], files))
            lines.append(f"{unit.label}: " + (f"approved again, {count} file(s) different from before" if count else "already approved, nothing changed"))
        else:
            lines.append(f"{unit.label}: approved, {len(files)} file(s)")
        approved[unit.key] = files
    save(approved)
    return "skill-guard: " + lines[0] if len(lines) == 1 else "skill-guard:\n" + "\n".join("- " + line for line in lines)


def status(approved, cwd, project):
    lines = []
    for unit in skills.everything(cwd, project):
        state = "not approved" if unit.key not in approved else "CHANGED" if changes(approved[unit.key], unit.files()) else "approved"
        lines.append(f"{state}: {unit.label}")
    return "skill-guard:\n" + ("\n".join("- " + line for line in sorted(lines)) or "No skills found here.") + f"\nTo approve one, type /{APPROVE} and its name, or all."


def touches_approvals(event):
    args = event["tool_input"]
    if event["tool_name"] == "Bash":
        command = args.get("command", "")
        return bool(re.search(r"skill-guard\S*(?:approved\.json|guard\.py)", command))
    path = os.path.join(event.get("cwd") or "", args.get("file_path") or "")
    return os.path.realpath(path) == os.path.realpath(approvals_file())


def before_tool(event, cwd, project):
    answer = None
    if event["tool_name"] == "Skill":
        reason = problem(event["tool_input"].get("skill", "").removeprefix("/"), cwd, project)
        if reason:
            answer = "deny", reason + "\nOnly the person can approve it. Tell them, and don't work around it by reading or running the skill's files."
    elif touches_approvals(event):
        answer = "ask", "skill-guard: this touches the record of which skills you approved."
    if answer:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": answer[0], "permissionDecisionReason": answer[1]}}))


def before_expansion(event, cwd, project):
    name = event.get("command_name", "").removeprefix("/")
    if name == APPROVE:  # ends the turn with an answer, so nothing goes to the model
        print(json.dumps({"continue": False, "stopReason": approve(event.get("command_args", "").strip(), cwd, project)}))
        return
    reason = problem(name, cwd, project)
    if reason:
        print(json.dumps({"decision": "block", "reason": reason}))


def main():
    event = json.load(sys.stdin)
    cwd = pathlib.Path(event.get("cwd") or os.getcwd())
    project = pathlib.Path(os.environ.get("CLAUDE_PROJECT_DIR") or cwd)
    try:
        (before_tool if event["hook_event_name"] == "PreToolUse" else before_expansion)(event, cwd, project)
    except (BadApprovals, OSError) as e:
        print(f"skill-guard could not check this, so it was blocked. {e}", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
