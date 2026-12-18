# ADR-0019: The first Python package is `craticula`, published by trusted publishing from the public mirror

Status: Accepted   Date: 2026-12-08
Work items: #4263, Epic #4051

Classification: Public

## Context

ADR-0018 kept the Python package private under a placeholder name and left the public name and the release job to the first release. A published name and a
published version cannot be taken back, and the identity that publishes can push code to every user who installs the package, so these answers are written
down before the first publish. The .NET packages follow ADR-0010 (a GitHub Actions workflow, a short-lived credential from the registry, an environment the
maintainer approves) and ADR-0014 (signatures); the npm package follows ADR-0017, which this record mirrors for PyPI.

## Decision

1. **Name**: `craticula`, one unscoped project (PyPI has no scopes). When checked read-only on 2026-12-08, `https://pypi.org/pypi/craticula/json` answered 404 (the name is
   free), and so did `craticula-python`. PyPI also refuses a name that normalises to an existing one. The maintainer decides the name at the first publish; nothing is
   registered by the build. A published name cannot be taken back.
2. **Version**: `0.1.0`, classified Alpha. The package version follows the public API (`VERSIONING.md`), which is new, so it starts below 1.0.0. The spec version it passes
   (1.0.0) is stated separately in the README and checked against `spec/VERSION` by a test.
3. **Format**: pure Python, one wheel (`py3-none-any`) and one source distribution, Python 3.11 and newer (ADR-0018). One runtime dependency, `tzdata>=2024.1`, installed on Windows only
   (`sys_platform == "win32"`), because `zoneinfo` has no time-zone database there and the date filters need one (decided 2026-12-08, before the first release). Linux and macOS
   install nothing.
4. **Contents**: the `craticula` modules, `py.typed`, the metadata, the README and the LICENSE, checked as exact allow-lists for both distributions by the pack smoke; no test, no
   fixture, no launcher. The build backend is pinned to an exact version and the build tools are hash-pinned (`python/requirements-release.txt`).
5. **Publish**: a manual GitHub Actions workflow of the public mirror, for a tag `python-vX.Y.Z` on `main`. A first job without any publish identity checks the tag, the version
   and the registry, runs the checks and the pack smoke, and builds the distributions. A second job, behind a protected environment the maintainer approves, publishes those
   distributions by PyPI's trusted publishing (an OIDC identity named in PyPI's settings) with attestations. It runs no code of the package and stores no token.
6. **A spent version stays spent**: a version the registry accepted is never published again. A wrong release is yanked and the next patch version is released.

## Alternatives

- **An API token in a CI secret**: the exact exposure ADR-0010 avoids.
- **A scoped or longer name such as `craticula-python`**: the import package is `craticula`, and the unscoped name is free; a different name would make `pip install` and `import` disagree.
- **Publishing from Jenkins**: PyPI's trusted publishing supports GitHub Actions and a few other hosts, not Jenkins. A Jenkins job that starts the workflow (ADR-0012) is a later feature.
- **A hand-uploaded first version with a token**: unnecessary here, because PyPI accepts a *pending* trusted publisher for a project that does not exist yet, so the first version can go through the workflow too.
- **`setuptools` unpinned**: the build would change when setuptools does.

## Consequences

- Positive: no stored credential; the distributions the maintainer approved are the ones published; each file carries an attestation tying it to the workflow run.
- Negative: the first publish needs the maintainer's PyPI account, a two-factor setting and a pending trusted-publisher entry that no automation can create; a wrong name found at that
  point costs a rename.
- Follow-ups: a Jenkins job that starts the workflow; the same decisions for Go modules (feature 019).
- Compliance impact: a new external registry and a new publish identity. No personal data, no secret. The threat model records three new rows (spoofing, tampering, elevation of privilege).

## Compliance

Controls touched: supply chain (publish identity, attestations), secrets (none stored). Approvals: the maintainer, who is also the Tech Lead and the Security Officer in solo mode. Accepted on 2026-12-08.
