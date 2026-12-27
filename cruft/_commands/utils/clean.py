def clean_context(context):
    """Omit machine-specific and per-render fields from persisted project state."""
    for key in ("_output_dir", "_repo_dir", "_cruft_update"):
        context["cookiecutter"].pop(key, None)
    return context
