"""Load versioned prompts from `llm/prompts/<name>.v<N>.md`.

File format: a `# system` section and a `# user` section. The user section is a
`string.Template` (`$var`), so JSON or code braces in CV text need no escaping.
"""

import re
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from string import Template

PROMPTS_DIR = Path(__file__).parent / "prompts"
_FILE_RE = re.compile(r"^(?P<name>[a-z0-9_]+)\.v(?P<version>\d+)\.md$")
_SECTION_RE = re.compile(r"^# (system|user)\s*$", re.MULTILINE)


@dataclass(frozen=True)
class Prompt:
    name: str
    version: int
    system: str
    user_template: str

    @property
    def id(self) -> str:
        """Stored in scores.prompt_version and audit logs, e.g. `matcher.v1`."""
        return f"{self.name}.v{self.version}"

    def render_user(self, **values: str) -> str:
        return Template(self.user_template).substitute(**values)


def available_versions(name: str, prompts_dir: Path = PROMPTS_DIR) -> list[int]:
    versions = []
    for path in prompts_dir.glob(f"{name}.v*.md"):
        m = _FILE_RE.match(path.name)
        if m and m["name"] == name:
            versions.append(int(m["version"]))
    return sorted(versions)


def parse_prompt(name: str, version: int, text: str) -> Prompt:
    parts = _SECTION_RE.split(text)
    # parts = [preamble, "system", body, "user", body]
    sections = {parts[i]: parts[i + 1].strip() for i in range(1, len(parts) - 1, 2)}
    if set(sections) != {"system", "user"}:
        raise ValueError(f"{name}.v{version}.md needs exactly '# system' and '# user' sections")
    return Prompt(name, version, sections["system"], sections["user"])


@cache
def load_prompt(name: str, version: int | None = None, prompts_dir: Path = PROMPTS_DIR) -> Prompt:
    """Load `name` at `version`, or the highest version when `version` is None."""
    if version is None:
        versions = available_versions(name, prompts_dir)
        if not versions:
            raise FileNotFoundError(f"no prompt files for {name!r} in {prompts_dir}")
        version = versions[-1]
    path = prompts_dir / f"{name}.v{version}.md"
    return parse_prompt(name, version, path.read_text(encoding="utf-8"))
