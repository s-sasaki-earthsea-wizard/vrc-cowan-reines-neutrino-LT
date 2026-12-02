# Shared development guide

This is the project-wide source of truth for contributors and AI coding agents.
Tool-specific guides (such as `CLAUDE.md`) supplement, but do not duplicate, these rules.

## Project scope

- VRChat 物理学集会 LT: explain the Cowan–Reines delayed-coincidence experiment.
- Python: idealized signal/background generation, selection and evaluation.
- Geant4: simplified detector energy-deposition and timing response; detailed optical response is an extension.
- Follow [the implementation and experiment plan](docs/implementation_plan.md), [physics notes](docs/physics_notes.md), [Python model](docs/python_coincidence_model.md) and [data contract](docs/data_format.md).
- Keep observations separate from simulation truth; selection must not use truth labels. Distinguish historical results, model assumptions and simulation outputs.

## Language and code

- Discussion and slides: Japanese. Code comments, logs, errors, docstrings and Git commit messages: English.
- Python: PEP 8, snake_case functions, PascalCase classes, UPPER_SNAKE_CASE constants, Google-style docstrings.
- C++: follow Geant4 examples (PascalCase classes, `f`-prefixed members).
- HTML/JS: two-space indentation.

## Git and review

- Use `feature/*`, `fix/*`, `refactor/*`; target `main` with PRs. Keep one major change per commit.
- Commit subject: emoji + prefix + imperative English summary. Separate the subject from the body with a blank line, then describe changes in English bullets.
- Prefixes: ✨ feat, 🐞 fix, 📚 docs, 🎨 style, 🛠️ refactor, ⚡ perf, ✅ test, 🏗️ chore, 🚀 deploy, 🔒 security, 📝 update, 🗑️ remove.
- For AI-assisted commits, include the trailer `Assisted-by: AI`. Do not impersonate an AI as a human co-author or rewrite reviewed commit history to add trailers.

Example:

```text
📚 docs: Clarify simulation output contract

- Define the observation boundary
- Document validation requirements

Assisted-by: AI
```

- PR title follows the same prefix convention. For this repository, write the PR body in English, without a required duplicate Japanese summary; review discussion remains in Japanese. Include the scope, changes, verification (including what was not run), review points and the related Issue. Use `Closes #N` only when merging would satisfy that issue's acceptance criteria.
- AI-assisted PRs end with: `This PR was developed with AI assistance.`
- Keep acceptance checkboxes open until the associated work has been verified; a discussion draft does not close an Issue.

## Documentation and reproducibility

- `docs/` (including ADRs) is canonical and changes are reviewed through PRs.
- Wiki is an index with concise, sourced summaries and links, not a full copy. Label unmerged drafts and link to their PR/ref; update the canonical links after merging.
- Record actual verification versus planned tests, dependencies, random seeds, data/schema versions and model limitations. Keep large raw output out of Git.
