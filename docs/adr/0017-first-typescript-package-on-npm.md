# ADR-0017: The first TypeScript package is `craticula`, ESM only, published by trusted publishing from the public mirror

Status: Accepted   Date: 2026-11-28
Work items: #4061, Epic #4051

Classification: Public

## Context

ADR-0016 kept the TypeScript package private and left three answers to the first release: the public name and scope, whether CommonJS ships, and
the release job. A published name and a published version cannot be taken back, and the identity that publishes can push code to every user who
installs the package, so these answers are written down before the first publish. The .NET packages already follow ADR-0010 (a GitHub Actions
workflow, a short-lived credential from the registry, an environment the maintainer approves) and ADR-0014 (signatures from GitHub Actions).

## Decision

1. **Name**: `craticula`, one unscoped package. When checked on 2026-11-28 neither `craticula` nor `@craticula/core` existed on the registry. The port is
   one library, so a scope adds an organisation to register and nothing else. The maintainer decides the name at the first publish; nothing is registered by the build.
2. **Version**: `0.1.0`. The package version follows the public API (`VERSIONING.md`), which is new, so it starts below 1.0.0. The spec version it passes (1.0.0) is
   stated separately in the README and checked against `spec/VERSION` by a test.
3. **Format**: ESM only, Node 22 and newer, as ADR-0016. No CommonJS build.
4. **Contents**: the compiled library and its type declarations, the README, the LICENSE and the manifest, chosen by an allow-list (`files`), never by an ignore-list. No runtime
   dependency, no lifecycle script.
5. **Publish**: a manual GitHub Actions workflow of the public mirror, for a tag `typescript-vX.Y.Z` on `main`. A first job without any publish identity checks the tag, the
   version and the registry, builds the tarball and runs the pack smoke. A second job, behind a protected environment the maintainer approves, publishes that tarball with
   provenance by the registry's trusted publishing (an OIDC identity named in the registry's settings). It runs no code of the package and stores no token.
6. **A spent version stays spent**: a version the registry accepted is never published again. A wrong release is deprecated and the next patch version is released.

## Alternatives

- **A scope such as `@craticula/core`**: needs an organisation registered first, and the port is one package, so the scope buys nothing yet. It stays possible as a later rename only by
  publishing a new name; that cost is accepted.
- **A long-lived token in a CI secret**: the exact exposure ADR-0010 avoids.
- **Publishing from Jenkins**: the registry's provenance supports GitHub Actions and GitLab only. A Jenkins job that starts the workflow (ADR-0012) is a later feature.
- **Dual ESM and CommonJS**: doubles the surface to test for no requirement; ADR-0016 chose ESM.

## Consequences

- Positive: no stored credential; the tarball the maintainer approved is the one published; a user can see which workflow run built it.
- Negative: the first publish needs the maintainer's registry account, a two-factor setting and a trusted-publisher entry that no automation can create; a wrong name found at that
  point costs a rename.
- Follow-ups: a Jenkins job that starts the workflow; the same decisions for PyPI and Go modules (features 018 and 019).
- Compliance impact: a new external registry and a new publish identity (hard rule 1's kind). No personal data, no secret. The STRIDE rows S2, T10 and E2 are in `docs/architecture/threat-model.md`.

## Compliance

Controls touched: supply chain (publish identity, provenance), secrets (none stored). Approvals: the maintainer, who is also the Tech Lead and the Security Officer in solo mode. Accepted on 2026-11-28.
