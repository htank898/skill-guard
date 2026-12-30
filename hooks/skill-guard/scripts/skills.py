"""Finds the files behind a skill's name, and takes their fingerprint."""
import hashlib
import json
import os
import pathlib
import re
import stat

IGNORED_FOLDERS = {".git", "__pycache__"}  # Python writes __pycache__ whenever a skill's script runs
IGNORED_FILES = {".DS_Store"}


def config():
    return pathlib.Path(os.environ.get("CLAUDE_CONFIG_DIR") or pathlib.Path.home() / ".claude")


class Unit:
    """What is approved together: a skill's folder, a single command file, or a whole plugin."""

    def __init__(self, key, path, names):
        self.key, self.path, self.names = key, pathlib.Path(path), names

    @property
    def label(self):
        return self.key if self.key.startswith("plugin ") else f"{self.names[0]} ({self.path})"

    def files(self):
        """{relative name: sha256}, reading through links so that a link pointed elsewhere counts as a change."""
        if not self.path.is_dir():
            return {self.path.name: digest(self.path)} if self.path.exists() else {}
        found, seen = {}, set()
        for folder, folders, files in os.walk(self.path, followlinks=True, onerror=fail):
            real = os.path.realpath(folder)
            if real in seen:  # a link that loops back
                folders[:] = []
                continue
            seen.add(real)
            folders[:] = [f for f in folders if f not in IGNORED_FOLDERS]
            for name in files:
                if name not in IGNORED_FILES:
                    full = os.path.join(folder, name)
                    found[os.path.relpath(full, self.path)] = digest(full)
        return found


def fail(error):
    raise error


def digest(path):
    try:
        mode = os.stat(path).st_mode
    except FileNotFoundError:
        return "broken link to " + os.readlink(path)
    if not stat.S_ISREG(mode):
        return "not a file"
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest() if hasattr(hashlib, "file_digest") else hashlib.sha256(f.read()).hexdigest()


def declared_name(skill_file):
    head = re.match(r"\ufeff?---\s*\n(.*?)\n---", skill_file.read_text(encoding="utf-8", errors="replace"), re.S)
    line = head and re.search(r"^name:[ \t]*(.+?)[ \t]*$", head[1], re.M)
    return line[1].strip("\"'") if line else None


def folder_unit(folder, prefix=""):
    folder = pathlib.Path(os.path.abspath(folder))
    skill_file = folder / "SKILL.md"
    names = [folder.name]
    if skill_file.is_file():
        name = declared_name(skill_file)
        if name and name not in names:
            names.insert(0, name)
    return Unit(str(folder), folder, [prefix + n for n in names])


def roots(cwd, project):
    """The .claude folders a session here reads skills from: personal, then each folder up to the top of the repository."""
    found = [config()]
    for start in (cwd, project):
        chain = [start, *start.parents]
        top = next((i for i, p in enumerate(chain) if (p / ".git").exists()), 0)
        found += [p / ".claude" for p in chain[: top + 1]]
    return list(dict.fromkeys(found))


def loose(cwd, project):
    """Skills and commands that are not part of a plugin."""
    for root in roots(cwd, project):
        for skill_file in sorted(root.glob("skills/*/SKILL.md")):
            yield folder_unit(skill_file.parent)
        for command in sorted(root.glob("commands/**/*.md")):
            name = ":".join(command.relative_to(root / "commands").with_suffix("").parts)
            yield Unit(str(command), command, list(dict.fromkeys([name, command.stem])))
    for skill_file in sorted(config().glob("skills/synced/*/*/SKILL.md")):  # skills from the claude.ai account
        yield folder_unit(skill_file.parent, "anthropic-skills:")


def plugins(project):
    try:
        listed = json.loads((config() / "plugins/installed_plugins.json").read_text(encoding="utf-8"))["plugins"]
    except FileNotFoundError:
        return
    for name, installs in listed.items():
        for install in installs:
            home = install.get("projectPath")
            if home and pathlib.Path(home) not in (project, *project.parents):
                continue
            # keyed by name, because an update moves a plugin to a new folder
            yield Unit(f"plugin {name}", install["installPath"], [name.split("@")[0]])


def nested(name, cwd, project):
    """apps/web:deploy is the skill deploy in apps/web/.claude/skills."""
    where, _, skill = name.rpartition(":")
    if where and ".." not in pathlib.PurePath(where).parts:
        for root in roots(cwd, project)[1:]:
            base = root.parent / where / ".claude/skills"
            for skill_file in base.glob("*/SKILL.md"):
                unit = folder_unit(skill_file.parent)
                if skill in unit.names:
                    yield unit


def everything(cwd, project):
    return list({u.key: u for u in [*loose(cwd, project), *plugins(project)]}.values())


def find(name, cwd, project):
    """Every unit that could answer to this name. Which one Claude Code picks can change, so all of them count."""
    units = [u for u in loose(cwd, project) if name in u.names]
    units += [u for u in plugins(project) if name.split(":")[0] in u.names and ":" in name]
    units += nested(name, cwd, project)
    return list({u.key: u for u in units}.values())
