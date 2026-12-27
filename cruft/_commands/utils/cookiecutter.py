import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, Optional
from urllib.parse import urlparse

from cookiecutter.config import get_user_config
from cookiecutter.generate import generate_context
from cookiecutter.hooks import find_hook, run_script
from cookiecutter.prompt import choose_nested_template, prompt_for_config
from cookiecutter.repository import expand_abbreviations
from cookiecutter.utils import work_in
from git import GitCommandError, Repo

from cruft.exceptions import InvalidCookiecutterRepository, UnableToFindCookiecutterTemplate

CookiecutterContext = Dict[str, Any]


#################################
# Cookiecutter helper functions #
#################################


def resolve_template_url(
    url: str, config_file: Optional[Path] = None, default_config: bool = False
) -> str:
    config_dict = get_user_config(
        config_file=str(config_file) if config_file else None, default_config=default_config
    )
    abbrev_key = "abbreviations"
    if abbrev_key in config_dict:
        url = expand_abbreviations(url, config_dict[abbrev_key])
    parsed_url = urlparse(url)
    # If we are given a file URI, we should convert
    # relative paths to absolute paths. This is to
    # make sure that further operations like check/update
    # work properly in case the generated project directory
    # does not reside in the same relative path.
    if not parsed_url.scheme or parsed_url.scheme == "file":
        file_path = (Path(parsed_url.netloc) / Path(parsed_url.path)).absolute()
        # Below is to handle cases like "git@github.com"
        # which passes through to this block, but will obviously not
        # exist in the file system.
        # In this case we simply return the URL. If the user did
        # pass in a valid file path that does not exist, we do not need to
        # worry as we will never to be able use it in check/update etc. anyway
        if file_path.exists():
            return str(file_path)
    return url


def get_cookiecutter_repo(
    template_git_url: str,
    cookiecutter_template_dir: Path,
    checkout: Optional[str] = None,
    **clone_kwargs,
) -> Repo:
    try:
        repo = Repo.clone_from(template_git_url, cookiecutter_template_dir, **clone_kwargs)
    except GitCommandError as error:
        raise InvalidCookiecutterRepository(
            template_git_url, f"Failed to clone the repo. {error.stderr.strip()}"
        ) from None
    if checkout is not None:
        try:
            repo.git.checkout(checkout)
        except GitCommandError as error:
            raise InvalidCookiecutterRepository(
                template_git_url,
                f"Failed to check out the reference {checkout}. {error.stderr.strip()}",
            ) from None
    repo.submodule_update(recursive=True, force_reset=True)
    return repo


def run_pre_prompt(directory: Path):
    # Cruft already operates in a disposable clone.
    with work_in(directory):
        for script in find_hook("pre_prompt") or []:
            run_script(script, directory)


def select_template(root: Path, directory: Optional[str], no_input: bool, accept_hooks: bool):
    """Resolve nested menus once and persist the selected relative directory."""
    root = root.resolve()
    current = (root / (directory or "")).resolve()
    current.relative_to(root)
    while current.is_dir():
        if accept_hooks:
            run_pre_prompt(current)
        config = current / "cookiecutter.json"
        if not config.is_file():
            break
        context = generate_context(context_file=config)
        values = context["cookiecutter"]
        if any(p.is_dir() for p in current.glob("*cookiecutter*")) or not (
            isinstance(values.get("templates"), dict) or isinstance(values.get("template"), list)
        ):
            break
        selected = Path(choose_nested_template(context, str(current), no_input)).resolve()
        if selected == current:
            raise UnableToFindCookiecutterTemplate(current)
        selected.relative_to(current)
        current = selected
        directory = current.relative_to(root).as_posix()
        sys.path.append(str(current))
    return current, directory


def _validate_cookiecutter(cookiecutter_template_dir: Path, context):
    env = context["cookiecutter"].get("_jinja2_env_vars", {})
    main_cookiecutter_directory: Optional[Path] = None

    for dir_item in cookiecutter_template_dir.glob("*cookiecutter*"):
        if (
            dir_item.is_dir()
            and env.get("variable_start_string", "{{") in dir_item.name
            and env.get("variable_end_string", "}}") in dir_item.name
        ):
            main_cookiecutter_directory = dir_item
            break

    if not main_cookiecutter_directory:
        raise UnableToFindCookiecutterTemplate(cookiecutter_template_dir)


def generate_cookiecutter_context(
    template_git_url: str,
    last_commit: str,
    cookiecutter_template_dir: Path,
    config_file: Optional[Path] = None,
    default_config: bool = False,
    extra_context: Optional[Dict[str, Any]] = None,
    no_input: bool = False,
    project_dir: Path = Path("."),
    checkout: Optional[str] = None,
) -> CookiecutterContext:
    if not (cookiecutter_template_dir / "cookiecutter.json").is_file():
        raise UnableToFindCookiecutterTemplate(cookiecutter_template_dir)

    context_file = cookiecutter_template_dir / "cookiecutter.json"
    config_dict = get_user_config(
        config_file=str(config_file) if config_file else None, default_config=default_config
    )

    context = generate_context(
        context_file=context_file,
        default_context=config_dict["default_context"],
        extra_context=extra_context,
    )

    _validate_cookiecutter(cookiecutter_template_dir, context)
    # prompt the user to manually configure at the command line.
    # except when 'no-input' flag is set
    context["cookiecutter"] = prompt_for_config(context, no_input)
    context["cookiecutter"]["_template"] = template_git_url
    context["cookiecutter"]["_commit"] = last_commit

    context["cookiecutter"]["_cruft_update"] = False
    # include output dir in the context dict
    context["cookiecutter"]["_output_dir"] = os.path.abspath(project_dir)

    # include repo dir in the context dict
    context["cookiecutter"]["_repo_dir"] = os.path.abspath(cookiecutter_template_dir)

    # include checkout details in the context dict
    if checkout is not None:
        context["cookiecutter"]["_checkout"] = checkout

    return context


def get_extra_context_from_file(extra_context_file: Path) -> Dict[str, Any]:
    extra_context = {}
    if extra_context_file.exists():
        with open(extra_context_file, encoding="utf-8") as f:
            extra_context = json.load(f)
    return extra_context
