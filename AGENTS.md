# RenamePy: rules for AI assistants

## Checks

```bash
QT_QPA_PLATFORM=offscreen uv run --locked --with pytest-xdist python -m pytest Tests -q -n 6 --dist loadfile
uv run --no-sync ruff check modules scripts RenameFiles.py Tests
```

## Rules

- `run.sh`, `run.bat` and `scripts/launcher.py` are copies. Change them in the folder `launcher` next to this project.
- Never lose or overwrite a user's file: every rename goes through `safe_rename`, and the original value is in the journal
  before a file is changed.
- The preview uses the same naming code as the renaming (`RenamePlanner`). Do not write a second one.
- Scripts and tests must redirect the undo journal as `Tests/conftest.py` does, or they damage the user's real one.
- More invariants: section 2 of [HANDOFF.md](HANDOFF.md).

## When something was wrong: shift left

Applies to every bug, review finding and mistake of your own:

1. **Reproduce it first.** Write a test that shows the bug, run it, and check that it fails for the expected reason.
   Then fix the code without changing that test.
2. **Then ask why nothing caught it earlier,** and add the earliest automatic check that would have: linter or type rule,
   test, check script, hook, CI. A sentence in this file is the last choice, because nothing enforces it.
3. **Never weaken a check to get it green:** no skipped test, wider tolerance or removed assertion. If the test itself is
   wrong, say so and name the changed test in your report, so that it gets looked at.
4. **Before you call it done,** run the checks above and report the result, including what failed or did not run.

## Hooks

Claude Code runs `.claude/hooks/shift_left.py` by itself (see `.claude/settings.json`); other assistants run the checks
by hand. It refuses edits of protected files, checks each edited file with ruff, and runs the tests before Claude
finishes. What is checked is in `.claude/hooks/shift_left.json`. Changes made with the shell are only noticed at the
end, so read the diff before you finish.
