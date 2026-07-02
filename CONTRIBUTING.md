# Contributing

Thanks for your interest in improving `ms-office-automation-mcp`. This guide
covers the conventions a PR must satisfy to be merged.

## Development setup

```powershell
git clone <repo-url>
cd "MS MCP"
.\setup.bat                 # Creates .venv, installs all extras
.\.venv\Scripts\Activate.ps1
pytest                      # All 386 tests must pass
```

The test suite uses `MockCOMRenderer` and runs without Microsoft Office.

## Pull-request checklist

- [ ] `pytest` passes locally (all 386 tests).
- [ ] New MCP tools include an entry in `main.py` and a row in the README's
      **Tool Reference** section.
- [ ] New environment variables are documented in the README's
      **Configuration** table and added to `config.py`.
- [ ] Public functions have docstrings; private helpers are prefixed `_`.
- [ ] No new top-level dependencies without justification in the PR description.
- [ ] PRs touching `prompts/**` or `agents/**` pass promptfoo validation
      (runs automatically in CI via `.github/workflows/promptfoo.yml`).
- [ ] `CHANGELOG.md` is updated under `[Unreleased]`.

## Code style

- **Python 3.11+** features welcome (`match`, structural typing, `Self`).
- Type-annotate every public function. Use `from __future__ import annotations`
  in modules that import only for typing.
- Prefer composition over inheritance. Use `dataclass`/`pydantic.BaseModel`
  for state containers.
- Async functions live in `tools/` and are dispatched via `_with_tool_hooks`
  in `main.py`. Synchronous helpers live in `cache/` and `core/`.
- COM-touching code MUST run on a per-app STA thread (`core/com_thread.py`).
  Never call `pythoncom.CoInitialize` from the main thread.

## Adding a new MCP tool

1. Add the impl function under `tools/<area>_tools.py`. Signature ends with
   `-> str` (JSON-serialised result).
2. Register it in `main.py`:
   ```python
   @mcp.tool()
   async def my_tool(arg: str = "") -> str:
       return await _with_tool_hooks("my_tool", my_tool_impl, arg=arg)
   ```
3. Add a row to the README **Tool Reference**.
4. Add tests in `tests/test_<area>.py`.

## Adding a new design theme

`templates/professional_themes.py` — add a `ColorPalette` + `AudienceProfile`
pair and register the theme name in `THEMES` and `AUDIENCE_PROFILES`. Make sure
contrast ratios pass WCAG AA (use `templates/professional_themes.color_science`).

## Security

Never commit secrets. The `core/security_interceptor.py` audit will catch most
accidental leaks, but use a tool like `gitleaks` locally before pushing.

Vulnerability reports: see [SECURITY.md](SECURITY.md).
