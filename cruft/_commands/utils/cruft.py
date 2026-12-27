import json
from pathlib import Path
from typing import Any, Dict

import typer
from git import GitCommandError, Repo

from cruft.exceptions import CruftAlreadyPresent, NoCruftFound

CruftState = Dict[str, Any]


#######################
# Cruft related utils #
#######################


def get_cruft_file(project_dir_path: Path, exists: bool = True) -> Path:
    cruft_file = project_dir_path / ".cruft.json"
    if not exists and cruft_file.is_file():
        raise CruftAlreadyPresent(cruft_file)
    if exists and not cruft_file.is_file():
        raise NoCruftFound(project_dir_path.resolve())
    return cruft_file


def is_project_updated(repo: Repo, current_commit: str, latest_commit: str, strict: bool) -> bool:
    return (
        # If the latest commit exactly matches the current commit
        latest_commit == current_commit
        # Or if there have been no changes to the cookiecutter
        or repo.commit(current_commit).tree == repo.commit(latest_commit).tree
        # or if the strict flag is off, we allow for newer commits to count as up to date
        or (
            repo.is_ancestor(repo.commit(latest_commit), repo.commit(current_commit)) and not strict
        )
    )


def json_dumps(cruft_state: Dict[str, Any]) -> str:
    text = json.dumps(cruft_state, ensure_ascii=False, indent=2, separators=(",", ": "))
    return text + "\n"


def report_input_changes(repo: Repo, state: CruftState, target: str) -> bool:
    """Compare committed questions without running hooks or importing extensions."""
    path = (Path(state.get("directory") or "") / "cookiecutter.json").as_posix()
    try:
        before, after = [
            json.loads(repo.git.show(f"{repo.commit(ref).hexsha}:{path}"))
            for ref in (state["commit"], target)
        ]
    except (GitCommandError, ValueError):
        # A pre-prompt hook may generate the configuration.
        return False
    if not isinstance(before, dict) or not isinstance(after, dict):
        return False
    changed = False
    for key, value in after.items():
        if key.startswith("_") or (key in before and before[key] == value):
            continue
        changed = True
        label = "Changed" if key in before else "New"
        typer.echo(
            f"{label} template question {key!r} (template value {json.dumps(value)})", err=True
        )
    if changed:
        typer.echo("Use cruft update -i to review the template questions.", err=True)
    return changed
