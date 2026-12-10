"""Validate version stamps and extract the exact tagged changelog section."""
import re
import sys
from pathlib import Path

def notes(changelog, tag):
    version = re.escape(tag.removeprefix("v"))
    pattern = rf"^##[ \t]+v?{version}(?:[ \t]+\([^\n]*\)|[ \t]+-[ \t]+[^\n]*)?[ \t]*\r?$"
    matches = list(re.finditer(pattern, changelog, re.M))
    if len(matches) != 1:
        raise ValueError(f"Expected exactly one changelog section for {tag}")
    start = matches[0].end()
    following = re.search(r"^##\s+", changelog[start:], re.M)
    body = changelog[start:start + following.start()] if following else changelog[start:]
    if not body.strip():
        raise ValueError(f"Empty changelog for {tag}")
    return body.strip() + "\n"

def main():
    import tomllib
    version = tomllib.loads(Path("pyproject.toml").read_text())["project"]["version"]
    manifest = Path("plugin.yaml").read_text()
    if not re.search(r'^version:\s*["\']?' + re.escape(version) + r'["\']?\s*$', manifest, re.M):
        raise ValueError("Plugin manifest and project version disagree")
    if not re.search(r'^__version__\s*=\s*["\']?' + re.escape(version) + r'["\']?\s*$', Path("__init__.py").read_text(), re.M):
        raise ValueError("Heartbeat and project version disagree")
    tag = "v" + version
    Path(sys.argv[1]).write_text(notes(Path("CHANGELOG.md").read_text(), tag))
    print(tag)

if __name__ == "__main__":
    main()
