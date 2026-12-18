# ADR-0018: Where the Python port lives and how it is built

Status: Accepted   Date: 2026-12-07
Work items: #4258, Epic #4051

Classification: Public

## Context

The ports implement the frozen spec (1.0.0) and are graded by the same conformance runner as the C# and TypeScript code. Before the real
Python port starts, a walking skeleton (a conformance driver for one fixture family on PostgreSQL) has to settle the questions every
later Python feature builds on: where the code lives, how it is released, which Python it needs, how it is packaged, which tools check
it, and how those tools are locked. The TypeScript port answered the same questions in ADR-0016; this record does it for Python.

## Decision

1. **Layout**: a `python/` folder in this repository, next to `csharp/` and `typescript/`. The import package is `craticula`, in
   `python/src/craticula/`. The tests are in `python/tests/`. Reason: one repository keeps the spec, the fixtures and every implementation in step, as the other ports do.
2. **Tag prefix** for later releases: `python-vX.Y.Z` (`dotnet-vX.Y.Z` and `typescript-vX.Y.Z` exist already). Reason: the prefix names the folder, so a tag says which package it releases.
3. **Minimum Python: 3.11.** Python 3.10 reached end of life in October 2026; 3.11 is the oldest maintained line. CI runs 3.11 and the
   newest stable Python (3.14 today). The minimum is reviewed before 3.11's end of life in October 2027.
4. **Packaging**: `pyproject.toml` with `setuptools` as the build backend, a `src` layout, and `requires-python = ">=3.11"`. The
   skeleton is private (the `Private :: Do Not Upload` classifier) and named `craticula-python-skeleton`; the public name is decided
   with the first release. Nothing is built or published by this feature.
5. **Dependencies**: zero runtime dependencies (amended 2026-12-08 by ADR-0019: `tzdata`, on Windows only). The development tools are two (`mypy`, `coverage`) in a `dev` dependency group, each
   pinned to an exact version at least 14 days old; the limit is three.
6. **Locking**: `requirements-dev.txt` (a `.txt` file, because Dependabot reads only `.txt` requirement files) pins every development package, with the SHA-256 of every wheel of the release, and is installed
   with `pip install --require-hashes --only-binary :all:`. That is the equivalent of `npm ci`: it installs exactly the locked files and
   fails when a version or a hash differs, because a tampered or re-uploaded release would otherwise install unnoticed. Dependabot's `pip` ecosystem proposes changes with the same 14-day cooldown as the others.
7. **Tests and checks**: the standard library `unittest` runs the tests; `mypy --strict` type checks the package and its tests (0
   errors); `coverage` enforces at least 90% line and branch coverage of the package. No test framework is added.
8. **The driver command**: `python3 python/driver.py`, a launcher that adds `src` to the import path, so the runner needs no installed
   package. Reason: the runner starts the command without a shell, so an environment variable or a `cd` in the command would not work.

## Alternatives

- **Python 3.10 as the minimum**: wider reach, but it is out of support; a new package should not start on an unmaintained line.
- **pytest, ruff, black**: each is a development dependency and each can be a supply-chain entry point. `unittest` and `mypy` need
  no more than the two tools the port already has; formatting and lint tools can be added later if the limit of three allows.
- **A lock file without hashes** (a plain `pip freeze`): it pins versions but not the files; a re-uploaded or tampered release would
  install unnoticed. Hash checking is the point of the lock.
- **`hatchling` or `flit` as the backend**: nothing is built in this feature, so a second tool would only add a download. The release
  feature may revisit the backend.
- **Installing the package into the test environment**: a path insert in the tests and the launcher is enough, and it keeps the
  install step to the development tools only.

## Consequences

- Positive: the same toolchain shape as the TypeScript port (locked tools, strict types, a coverage gate, no runtime dependency), a
  driver command that works on every platform the runner supports, and a reproducible install.
- Negative: the lock file is larger than a plain list, because it carries the hash of every platform's wheel; regenerating it is a
  manual step until a tool does it.
- Follow-ups: the public package name, trusted publishing and the release job (the Python release feature); the Python SEC-2 lint
  with the SQL compilers; the STRIDE rows with the request adapter.
- Compliance impact: a new ecosystem (PyPI packages) is recorded in the approved stack. No personal data, no secret.

## Compliance

Controls touched: supply chain (locked, hash-checked development tools, a 14-day cooldown), secrets (none). Approvals: the maintainer,
who is also the Tech Lead in solo mode. Accepted on 2026-12-07.
