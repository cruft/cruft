import json
import shutil
from pathlib import Path

from git import Repo
from typer.testing import CliRunner

import cruft
from cruft._cli import app
from cruft._commands import utils
from cruft.exceptions import InvalidCookiecutterRepository


def commit(root):
    repo = Repo.init(root)
    repo.git.add("-A")
    repo.git.execute(
        [
            "git",
            "-c",
            "user.name=test",
            "-c",
            "user.email=t@example.com",
            "commit",
            "-qm",
            "template",
        ]
    )
    repo.close()


def test_nested(tmp_path):
    root = tmp_path / "template"
    shutil.copytree(Path(__file__).parent / "testdata" / "nested-templates", root)
    commit(root)
    project = cruft.create(str(root), tmp_path)
    assert project.name == "nested-app"
    assert json.loads((project / ".cruft.json").read_text())["directory"] == "fake-project"
    assert cruft.diff(project, exit_code=True)
    (project / "extra").write_text("local")
    assert cruft.diff(project, exit_code=True)
    assert not cruft.diff(project, exit_code=True, include_new_files=True)
    assert cruft.diff(project, exit_code=True, include_new_files=True, path=Path("_"))
    (project / ".cruft.json").unlink()
    assert cruft.link(str(root), project, skip=["_"])
    assert json.loads((project / ".cruft.json").read_text())["skip"] == ["_"]


def test_render_and_update(tmp_path, monkeypatch):
    root = tmp_path / "template"
    target = root / "{{cookiecutter.name}}"
    target.mkdir(parents=True)
    config = {
        "name": ["app", "other"],
        "_private": "original",
        "options": {"color": "blue"},
        "_copy_without_render": ["literal"],
    }
    (root / "cookiecutter.json").write_text(json.dumps(config))
    (target / "literal").write_text("{{ cookiecutter.name }}")
    (target / "old").write_text("remove")
    (target / "value").write_text("{{ cookiecutter._private }} {{cookiecutter.options.color}}")
    commit(root)
    project = cruft.create(str(root), tmp_path, accept_hooks=False)
    state = project / ".cruft.json"
    initial = state.read_bytes()
    assert (project / "literal").read_text() == "{{ cookiecutter.name }}"
    assert (project / "value").read_text() == "original blue"
    (project / "pyproject.toml").write_text("# 🐍", encoding="utf-8")
    (target / "old").unlink()
    config["_private"] = "changed"
    config["new_setting"] = "default"
    (root / "cookiecutter.json").write_text(json.dumps(config))
    (root / "hooks").mkdir()
    (root / "hooks/pre_prompt.py").write_text("raise RuntimeError('disabled')")
    commit(root)
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "diff.mnemonicprefix")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", "true")
    runner = CliRunner()
    args = ["-p", str(project)]
    result = runner.invoke(app, ["check", "-q", *args])
    assert result.exit_code == 1 and not result.output
    result = runner.invoke(app, ["check", *args])
    assert "new_setting" in result.output
    result = runner.invoke(app, ["update", "--dry-run", "--show-changes", *args])
    assert result.exit_code == 0, result.exception
    assert (
        "-remove" in result.output and state.read_bytes() == initial and (project / "old").exists()
    )
    result = runner.invoke(app, ["update", *args], input="v\ny\n")
    assert result.exit_code == 0, result.exception
    assert not (project / "old").exists()
    assert cruft.update(project, extra_context={"options": {"color": "green"}})
    assert (project / "value").read_text() == "original green"
    assert cruft.update(project, refresh_private_variables=True)
    assert (project / "value").read_text() == "changed green"
    result = runner.invoke(app, ["check", "-q", *args])
    assert result.exit_code == 0 and not result.output


def test_pre_prompt_and_delimiters(tmp_path):
    root = tmp_path / "template"
    target = root / "{[cookiecutter.name]}"
    target.mkdir(parents=True)
    (target / "value").write_text("{[cookiecutter.name]}")
    (root / "hooks").mkdir()
    config = {
        "name": "app",
        "_jinja2_env_vars": {"variable_start_string": "{[", "variable_end_string": "]}"},
    }
    (root / "hooks/pre_prompt.py").write_text(
        f"from pathlib import Path\nPath('cookiecutter.json').write_text({json.dumps(config)!r})"
    )
    commit(root)
    project = cruft.create(str(root), tmp_path)
    assert (project / "value").read_text() == "app"
    assert cruft.diff(project, exit_code=True)


def test_remote():
    assert utils.cookiecutter.resolve_template_url("gh:cruft/cruft").startswith(
        "https://github.com/cruft/cruft"
    )
    url = "https://user:secret@example.org/path"
    assert "secret" not in str(InvalidCookiecutterRepository(url, f"failed: {url}"))
