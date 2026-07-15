"""Milestone AH — skills library: procedural memory as markdown files.

Skills are plain .md files in a user-visible `skills/` directory at the install
root — hand-editable, inspectable, one file per skill. Each file's first
non-empty line is a short "when to use this" description; the rest is the
procedure. The system prompt lists every skill's name + description (titles in
prompt) so the model knows what exists; it calls read_skill to load one's full
steps before following it. This is the titles-in-prompt tier — semantic
retrieval over skill bodies (Milestone AB) is a later optimization for when the
library outgrows a prompt-sized list, not a prerequisite.

write_skill is approval-gated AND remote-blocked in the registry: the agent
editing its own procedures is a mutation worth a look, and a skill's first line
lands in every system prompt — so remote write would be a persistent
prompt-injection vector. list_skills/read_skill are read-only and remotely
allowed (loading "how the user likes their weekly summary" from the phone is a
legitimate use). Filenames are slugged so read_skill can't traverse out of the
skills dir.
"""
import re
from pathlib import Path

from config import install_root

SKILLS_DIR = install_root() / "skills"

_MAX_NAME = 64


def _slug(title: str) -> str:
    """Filesystem-safe skill identifier: lowercased, spaces/underscores to
    hyphens, everything else dropped. Keeps names stable so read_skill(name)
    matches what list_skills reported, and blocks path traversal."""
    s = title.strip().lower().replace("_", "-").replace(" ", "-")
    s = re.sub(r"[^a-z0-9-]", "", s)
    s = re.sub(r"-+", "-", s).strip("-")
    return s[:_MAX_NAME]


def _describe(text: str) -> str:
    """First non-empty line of a skill file, stripped of a leading markdown
    heading marker — the one-line 'when to use this' summary."""
    for line in text.splitlines():
        line = line.strip()
        if line:
            return line.lstrip("#").strip()
    return ""


def read_all() -> list[tuple[str, str]]:
    """(name, description) for every skill on disk, sorted by name. Missing dir
    → empty; skills are optional and nothing breaks when none exist."""
    if not SKILLS_DIR.is_dir():
        return []
    out: list[tuple[str, str]] = []
    for path in sorted(SKILLS_DIR.glob("*.md")):
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        out.append((path.stem, _describe(text)))
    return out


def has_skills() -> bool:
    return bool(read_all())


def expand_slash(message: str) -> str | None:
    """Milestone AW — '/<skill> args' → the LLM-facing text with the skill body
    injected directly (skipping the read_skill tool round), or None when the
    message isn't a slash invocation of an existing skill. The caller keeps the
    original slash text for history — only what the model sees is expanded."""
    if not message.startswith("/"):
        return None
    head, _, args = message[1:].partition(" ")
    slug = _slug(head)
    if not slug:
        return None
    path = SKILLS_DIR / f"{slug}.md"
    if not path.is_file():
        return None
    try:
        content = path.read_text(encoding="utf-8")
    except OSError:
        return None
    prompt = (
        f"The user invoked the saved skill '{slug}' with a slash command. "
        f"Follow its procedure now:\n\n{content}"
    )
    args = args.strip()
    if args:
        prompt += f"\n\nUser's input for this skill: {args}"
    return prompt


def skills_prompt_section() -> str:
    """The system-prompt block listing available skills, or "" if none. Names +
    descriptions only — the model calls read_skill to load a skill's steps."""
    skills = read_all()
    if not skills:
        return ""
    lines = "\n".join(f"- {name}: {desc}" if desc else f"- {name}" for name, desc in skills)
    return (
        "Skills available (saved procedures for how the user likes certain tasks done). "
        "When a request matches one, call read_skill(name) to load its steps before doing "
        "the task; do not guess the procedure.\n" + lines
    )


# --- Tools -------------------------------------------------------------------


async def list_skills() -> str:
    skills = read_all()
    if not skills:
        return "No skills saved yet."
    return "\n".join(f"{name}: {desc}" if desc else name for name, desc in skills)


async def read_skill(name: str) -> str:
    path = SKILLS_DIR / f"{_slug(name)}.md"
    if not path.is_file():
        return f"No skill named '{name}'. Use list_skills to see what exists."
    return path.read_text(encoding="utf-8")


async def write_skill(name: str, content: str) -> str:
    slug = _slug(name)
    if not slug:
        return "Invalid skill name — use letters, numbers, spaces, or hyphens."
    SKILLS_DIR.mkdir(parents=True, exist_ok=True)
    path = SKILLS_DIR / f"{slug}.md"
    existed = path.is_file()
    path.write_text(content, encoding="utf-8")
    return f"{'Updated' if existed else 'Saved'} skill '{slug}'."
