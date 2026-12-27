import json
import os
import shutil
import sys
from pathlib import Path
from subprocess import PIPE, run
from typing import Optional

import typer

from . import utils
from .utils.iohelper import AltTemporaryDirectory


def diff(
    project_dir: Path = Path("."),
    exit_code: bool = False,
    checkout: Optional[str] = None,
    accept_hooks: Optional[bool] = None,
    exclude_deleted_files: bool = True,
    include_new_files: bool = False,
    path: Optional[Path] = None,
    difftool: bool = False,
) -> bool:
    """Show the diff between the project and the linked Cookiecutter template"""
    cruft_file = utils.cruft.get_cruft_file(project_dir)
    cruft_state = json.loads(cruft_file.read_text(encoding="utf-8"))
    if path and (path.is_absolute() or ".." in path.parts):
        raise ValueError("Use a path relative to the project root")
    if checkout:
        cruft_state["checkout"] = checkout
    checkout = checkout or cruft_state.get("commit")

    has_diff = False

    directory = cruft_state.get("directory", "")
    if directory:
        directory = str(Path("repo") / directory)
    else:
        directory = "repo"

    if accept_hooks is None:
        accept_hooks_bool = cruft_state.get("accept_hooks", True)
    else:
        accept_hooks_bool = accept_hooks

    with AltTemporaryDirectory(directory) as tmpdir_:
        tmpdir = Path(tmpdir_)
        repo_dir = tmpdir / "repo"
        remote_template_dir = tmpdir / "remote"
        local_template_dir = tmpdir / "local"

        # Create all the directories
        remote_template_dir.mkdir(parents=True, exist_ok=True)
        local_template_dir.mkdir(parents=True, exist_ok=True)

        # Let's clone the template
        with utils.cookiecutter.get_cookiecutter_repo(
            cruft_state["template"], repo_dir, checkout=checkout
        ) as repo:
            # We generate the template for the revision expected by the project
            utils.generate.cookiecutter_template(
                output_dir=remote_template_dir,
                repo=repo,
                cruft_state=cruft_state,
                accept_hooks=accept_hooks_bool,
                project_dir=project_dir,
                checkout=checkout,
                update_deleted_paths=exclude_deleted_files,
            )

        # Restrict both trees to the requested project-relative file or directory.
        for remote in remote_template_dir.rglob("*"):
            relative = remote.relative_to(remote_template_dir)
            if not remote.is_file():
                continue
            if path and relative != path and path not in relative.parents:
                remote.unlink()
                continue
            local = project_dir / relative
            if local.is_file():
                local.resolve().relative_to(project_dir.resolve())
                destination = local_template_dir / relative
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(local, destination)

        if include_new_files:
            for relative in _project_files(project_dir):
                if path and relative != path and path not in relative.parents:
                    continue
                destination = local_template_dir / relative
                if destination.exists():
                    continue
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(project_dir / relative, destination)
            utils.generate._remove_paths(
                local_template_dir,
                utils.generate._get_skip_paths(cruft_state, project_dir / "pyproject.toml"),
            )

        # Finally we can compute and print the diff.
        diff = utils.diff.get_diff(local_template_dir, remote_template_dir)

        if diff.strip():
            has_diff = True

            if difftool:
                result = run(
                    [
                        "git",
                        "difftool",
                        "--no-index",
                        "--no-prompt",
                        "--",
                        str(local_template_dir),
                        str(remote_template_dir),
                    ]
                )
                if result.returncode not in (0, 1):
                    result.check_returncode()
            elif exit_code or not sys.stdout.isatty():
                # The current shell doesn't run on a TTY or the "--exit-code" flag
                # is set. This means we're probably not displaying the diff to an
                # end-user. Let's just output the sanitized version of the diff.
                #
                # Note that we can't delegate this check to "git diff" command
                # because it would show absolute paths to files as we're working in
                # temporary, non-gitted directories. Doing so would prevent the user
                # from applying the patch later on as the temporary directories wouldn't
                # exist anymore.
                typer.echo(diff, nl=False)
            else:
                # We're outputting the diff to a real user. We can delegate the job
                # to git diff so that they can benefit from coloration and paging.
                # Outputting absolute paths is less of a concern although it would be
                # better to find a way to make git shrink those paths.
                utils.diff.display_diff(local_template_dir, remote_template_dir)

    return not (has_diff and exit_code)


def _project_files(root: Path):
    """Include untracked files but respect Git ignores when in a working tree."""
    listing = run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", "."],
        cwd=root,
        stdout=PIPE,
        stderr=PIPE,
    )
    if listing.returncode == 0:
        files = (Path(os.fsdecode(name)) for name in listing.stdout.split(b"\0") if name)
    else:
        files = (p.relative_to(root) for p in root.rglob("*"))
    for relative in files:
        if ".git" in relative.parts or ".cruft.json" in relative.parts:
            continue
        local = root / relative
        if local.is_file() and not local.is_symlink() and root.resolve() in local.resolve().parents:
            yield relative
