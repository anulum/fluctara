# Git Hooks

Repo-local git hooks. Not installed by clone — enable once per clone:

```
git config core.hooksPath .githooks
```

Verify:

```
git config --get core.hooksPath   # must print `.githooks`
```

## Hooks

### `pre-push`

Blocks any push whose commit range includes a message missing the
mandatory `Co-Authored-By: Arcane Sapience <protoscience@anulum.li>`
trailer. The trailer is required by `~/.claude/CLAUDE.md` and
`agentic-shared/SHARED_CONTEXT.md`; two commits in PR #41 (`a320971`,
`02ea584`) merged without it — this hook prevents a repeat.

Dry-run by staging an empty commit on a test branch and pushing.
