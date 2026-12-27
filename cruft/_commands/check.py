import json
from pathlib import Path
from typing import Optional

import typer
from git import Git

from . import utils
from .utils import example
from .utils.iohelper import AltTemporaryDirectory


@example()
def check(
    project_dir: Path = Path("."),
    checkout: Optional[str] = None,
    strict: bool = True,
    quiet: bool = False,
) -> bool:
    """Checks to see if there have been any updates to the Cookiecutter template
    used to generate this project."""
    cruft_file = utils.cruft.get_cruft_file(project_dir)
    cruft_state = json.loads(cruft_file.read_text(encoding="utf-8"))
    checkout = checkout or cruft_state.get("checkout")
    with AltTemporaryDirectory() as cookiecutter_template_dir:
        with utils.cookiecutter.get_cookiecutter_repo(
            cruft_state["template"],
            Path(cookiecutter_template_dir),
            checkout,
            **({"filter": "blob:none"} if Git().version_info >= (2, 19) else {}),
            no_checkout=True,
        ) as repo:
            last_commit = repo.head.object.hexsha

            if utils.cruft.is_project_updated(repo, cruft_state["commit"], last_commit, strict):
                if not quiet:
                    typer.secho(
                        "SUCCESS: Good work! Project's cruft is up to date "
                        "and as clean as possible :).",
                        fg=typer.colors.GREEN,
                    )
                return True
            if not quiet:
                utils.cruft.report_input_changes(repo, cruft_state, last_commit)

        if not quiet:
            typer.secho(
                "FAILURE: Project's cruft is out of date! Run `cruft update` to clean this mess up.",
                fg=typer.colors.RED,
            )
        return False
