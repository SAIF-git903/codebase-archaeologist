# A Short History of pallets/flask

*Reconstructed from 200 PRs/commits on 2026-07-08. Claims marked as inferred are educated guesses — verify via cited PRs.*

Flask is a mature Python micro-framework—described in its own `pyproject.toml` as "a simple framework for building complex web applications"—that began as a thin wrapper around Werkzeug and Jinja and has grown into one of the most widely deployed Python web frameworks. The repository's history falls into several recognizable eras: an early **hardening period** (2017–2018) that tightened session and routing edge cases; a **2.x modernization wave** (2022–2023) that paid down accumulated technical debt through coordinated deprecation sweeps and a migration to `flit_core`; a **3.0/3.x architectural refactor** (2023–2024) introducing Sans-IO layering, mandatory Blinker signals, and a Python-version-floor ratchet; and an ongoing **3.1/3.2 polish era** (2024–present) focused on context-system correctness, security configuration, and toolchain hygiene. The current repository is at version `3.2.0.dev`, uses `flit_core` as its build backend, requires Python ≥ 3.10, and lists `blinker`, `click`, `itsdangerous`, `jinja2`, `markupsafe`, and `werkzeug` as mandatory runtime dependencies.

---

## Era 1 — Early Hardening (2017–2018)

### Session Cookies and Subdomain Routing

Flask's early PR history shows two related pain points: how session cookies are scoped, and how SERVER_NAME interacts with routing.

In 2017, (#2282) refactored the session cookie domain resolution logic to cache the `SERVER_NAME` detection result (previously re-evaluated on every request), add warnings for domains lacking a dot (e.g. `localhost`), and allow IP addresses in Chrome by omitting the leading dot. The PR explicitly called out prior work in (#2105) and noted that further simplification was expected as browser behavior standardized.

The following year, (#2635) addressed the long-standing issue #998 by introducing a `subdomain_matching` flag. Before this change, setting `SERVER_NAME` implicitly activated subdomain-based routing, surprising many users. The flag now requires an explicit opt-in. The PR notes record that this was originally considered a Werkzeug-level fix but was implemented in Flask as a pragmatic workaround, with further improvements deferred to a later release—improvements that eventually arrived in Flask 3.1 (see E073 below).

### The 413 / Connection Reset Quirk

(#2662) added documentation explaining why Flask's development server resets the connection rather than returning HTTP 413 when an upload exceeds `MAX_CONTENT_LENGTH`. The PR discussion confirms this was a known Werkzeug-level behavior being tracked separately. The documentation fix was motivated directly by multiple high-traffic Stack Overflow questions. The underlying Werkzeug behavior remains something to be aware of in development.

---

## Era 2 — Python Type System Investment (2022–2023)

### Generic Decorator Signatures

(#4477) improved Flask's type annotations for route decorators so that type checkers correctly preserve the wrapped function's original signature instead of collapsing it to a generic callable. This was prompted by issue #4476 and reflects a broader trend—visible throughout the 3.x era—of Flask investing seriously in static analysis support. The current `pyproject.toml` confirms both mypy (strict mode) and pyright are configured as first-class tools.

---

## Era 3 — The 2.3 Modernization Wave (Early 2023)

### Coordinated Deprecation and Documentation Sweep

Flask 2.3 was prepared through a concentrated burst of work in February–March 2023. The maintainer davidism explicitly coordinated the removal of previously-deprecated APIs—JSON config keys, context stack push/pop methods, `before_first_request`, and others—while simultaneously adding new deprecations for `got_first_request`, `locked_cached_property`, and MarkupSafe re-exports (#4995, #4973, #4968). Documentation was substantially expanded in the same window: a full rewrite of the Celery integration guide with a working example app, a new lifecycle document explaining Flask's application and request model, and improved Blueprint/Scaffold cross-referencing. This was explicitly framed as clearing accumulated technical debt before feature work resumed.

### Werkzeug URL Module Migration

(#5026) replaced Flask's use of `werkzeug.urls` with Python's standard `urllib.parse`, maintaining forward compatibility with Werkzeug 2.3's deprecation of that module. This is one of several Werkzeug-compatibility moves in this era; the pattern suggests the Pallets team was preparing for a synchronized major release across the stack. Blueprint name validation was also tightened in (#5014), raising a `ValueError` for empty names—a previously silent edge case reported in issue #5010.

### Build Backend Migration to flit_core

(#5177) migrated Flask from setuptools to `flit_core`. The motivation was explicitly stated: flit_core is simpler and faster, and eliminates `MANIFEST.in`. This decision is now baked into the repository's root `pyproject.toml`, which specifies `flit_core>=3.11,<4` as the build backend. **Do not switch build backends without understanding this history.**

---

## Era 4 — Flask 3.0: Sans-IO Architecture and Breaking Changes (Mid–Late 2023)

### The Sans-IO Split

The centerpiece of Flask 3.0 development was (#5127), which split `App` and `Blueprint` into Sans-IO and IO layers, mirroring an architectural pattern already established in Werkzeug. The explicit goal was to allow async frameworks—particularly Quart—to reuse Flask's core routing and configuration logic without inheriting its IO coupling. This structural decision is now embedded in the codebase and affects how `Scaffold`, `App`, and `Blueprint` relate to each other. **Do not flatten this hierarchy without reading (#5127) and the Sans-IO rationale.**

A follow-up in Flask 3.0.3 (#5461) moved the `cli` attribute out of the Sans-IO scaffold layer, since it is Flask-specific and should not live in shared code. This cleanup is consistent with the Sans-IO intent.

### Blinker Becomes Required

(#5058) promoted blinker from an optional to a required dependency, enabling always-available signals and async signal subscriber support (#5049). This is reflected in the current `pyproject.toml` where `blinker>=1.9.0` appears in the mandatory `dependencies` list. **Do not treat blinker as optional; it is now a hard dependency and the signal machinery always runs.**

The `signals_available` flag, which had previously allowed code to conditionally use signals, was removed as part of the 3.0 deprecation cleanup (#5223, #5242).

### Werkzeug 2.3 Compatibility

A concentrated effort (E013; #5053, #5054, #5058) adapted Flask's cookie handling, session cookie domain defaults, and test infrastructure for Werkzeug 2.3. The minimum Werkzeug version was bumped to 2.3 as part of the 2.3.0 release, then further to 3.1 in the Flask 3.1 cycle. The current minimum is `werkzeug>=3.1.0`.

### Python 3.12 / importlib Migration

(#5157) replaced the deprecated `pkgutil.get_loader` with `importlib.util.find_spec` for Python 3.12 compatibility. A regression was discovered immediately (#5161) because `find_spec` raises `ValueError` in certain cases that `pkgutil.get_loader` had silently swallowed—illustrating that these two APIs are not drop-in replacements. Tests relying on `pkgutil.get_loader` were later removed proactively (#5702) ahead of Python 3.14, which removes the API entirely.

### Security: Vary Header and Session Cookie

During the 2.3 release sprint (E017), a security advisory (GHSA-m2qf-hxjv-5gpq) was issued around inconsistent `Vary: Cookie` header handling for sessions. The fix was backported to the 2.2.x line as 2.2.5, demonstrating that session-related changes carry security implications and require careful coordination.

---

## Era 5 — Flask 3.1: Security Features and Routing Fixes (Late 2024)

### Python Floor Ratchet and Dependency Bumps

(#5615, #5620) dropped Python 3.8 (EOL) and raised the minimum to 3.9, aligning with upstream dependencies including MarkupSafe. Minimum dependency versions were simultaneously bumped: Werkzeug to 3.1, ItsDangerous to 2.2, Blinker to 1.9. The current `pyproject.toml` requires Python ≥ 3.10 (a further raise, reflecting subsequent work), so these intermediate floors are historical waypoints rather than the current state.

### New Security Configuration Surface

Flask 3.1 added significant new configuration options with security implications:

- **`SECRET_KEY_FALLBACKS`** (#5632): enables secret key rotation without immediately invalidating all existing sessions.
- **`TRUSTED_HOSTS`** (#5634): validates the request `Host` header against an allowlist, guarding against host-header injection.
- **`SESSION_COOKIE_PARTITIONED`** (#5623): adds the `Partitioned` attribute to session cookies, requiring Werkzeug 3.1 APIs.
- **Automatic OPTIONS disable** (#5496): allows security-audit-driven suppression of Flask's automatic method enumeration.

These configuration options now form a documented security surface. **Removing or silently ignoring any of them would constitute a security regression.**

SERVER_NAME's long-standing interference with subdomain and host matching (the issue partially addressed by `subdomain_matching` in 2018) was also fixed in this cycle (#5630), closing a multi-year saga.

### `__version__` Removal (Deferred to 3.2)

The maintainer discovered during 3.1 preparation that `__version__` had been marked for deprecation but never actually removed (#5648, #5649). The removal was rescheduled to Flask 3.2. At the time of writing (version `3.2.0.dev`), code depending on `flask.__version__` should be considered deprecated.

---

## Era 6 — Flask 3.2: Context System Refactor (2025–Present)

### Merging Request and App Contexts

(#5812) merged `RequestContext` into `AppContext`, eliminating a long-standing architectural duplication. The public API—proxies, teardown hooks, context managers—was preserved unchanged, but the internal implementation was deduplicated and the documentation substantially rewritten. The author solicited real-world testing from the Indico project before merging. **This is a significant internal change; code that reaches into `RequestContext` internals rather than using the public proxy API will break.**

### Explicit AppContext Passing Through Dispatch

(#5818) refactored Flask's request dispatch pipeline to pass the current `AppContext` object explicitly through dispatch methods, replacing implicit proxy access. The motivation was dual: performance improvement (especially for Quart and async views, following a proposal in #5229) and cleaner context-passing semantics. A deprecation period was included for backward compatibility.

### Teardown Robustness and ExceptionGroup

(#5928, part of the 3.1.3 release) made teardown callbacks more robust by ensuring all callbacks are invoked even when some raise exceptions. On Python 3.11+, multiple teardown errors are now collected into an `ExceptionGroup` rather than silently swallowing all but the first. Code that previously relied on teardown errors being suppressed after the first failure should be reviewed.

### Context Lifecycle Bugs Fixed

(#5797) corrected a reversed-order bug in the test client's preservation of request contexts, where `session` reflected the wrong (oldest) response state. (#5799) refactored `stream_with_context` to properly store and push the app context before the request context for async views. These were incident-response fixes for subtle bugs in the context machinery.

### Toolchain Migration to uv

(#5727, #5730, #5731) switched the project's development toolchain to `uv` for dependency management across tox, pre-commit, CI workflows, and ReadTheDocs. This is visible in the repository root's `uv.lock` file. The SLSA provenance workflow was also dropped (#5754) because PyPI's trusted publishing now provides built-in attestation, making it redundant.

---

## Ongoing: Documentation and Correctness Maintenance

Across the entire history, a steady stream of documentation corrections, broken link fixes, and type annotation improvements runs in parallel with feature work. Notable patterns:

- External project links (Blinker, Hypercorn, SQLAlchemy import paths) go stale regularly (#5020, #5024, #5313, #5171). When you add an external link to documentation, expect it to need updating within a year or two.
- Eventlet has been deprecated and its documentation removed (#5827, E090); gevent is now the documented async monkey-patching path.
- HTTP Public Key Pinning (HPKP) documentation was removed (#5695) because all major browsers have dropped support.
- The test suite removed tests for invalid Unicode `Host` headers (#5962) that had been added during Python 2/3 confusion—a reminder that old tests can encode incorrect assumptions.

---

## Chesterton's Fences

The following things may look like obvious improvements to a newcomer. Each has history that makes the situation more complex than it appears. Read the cited PRs before changing anything in this list.

**1. The `subdomain_matching = False` default** (#2635, #5630)
Enabling subdomain matching by default was deliberately avoided because it caused widespread surprise when `SERVER_NAME` was set. The opt-in flag exists to prevent a class of routing bugs that confused users for years. Do not flip the default.

**2. Blinker as a hard dependency** (#5058, #5049)
Blinker was made mandatory—not optional—so that signal subscribers, including async subscribers, always work without conditional guards. Re-introducing an optional path would break the assumption that `signals_available` is always `True` (and that flag was already removed).

**3. The flit_core build backend** (#5177)
The switch from setuptools was intentional and simplified the packaging configuration significantly. Re-introducing setuptools or another backend would require re-adding `MANIFEST.in` and other machinery that was deliberately eliminated.

**4. The Sans-IO App/Blueprint split** (#5127, #5461)
The separation of Sans-IO scaffold code from Flask-specific IO code exists to support Quart and other async frameworks reusing Flask internals. Collapsing these layers—or moving IO concerns back into the scaffold—would break Quart's dependency on the shared code.

**5. The merged App/Request context** (#5812, #5818)
`RequestContext` was merged into `AppContext` after careful community testing. The public proxy API is unchanged, but internal attribute access patterns differ. Do not re-split these or add new context classes without understanding why the duplication was eliminated.

**6. SECRET_KEY_FALLBACKS and TRUSTED_HOSTS** (#5632, #5634)
These are documented security features with explicit design rationale. Any change to how they are validated or applied should be treated as a security-sensitive change and reviewed accordingly.

**7. Teardown ExceptionGroup behavior** (#5928)
Teardown callbacks now raise `ExceptionGroup` (Python 3.11+) when multiple teardowns fail, rather than silently dropping errors. Code that catches `Exception` in tests around teardown may need to handle `ExceptionGroup` as well. Reverting to silent suppression would re-introduce the original bug.

**8. `pkgutil.get_loader` removal** (#5157, #5161, #5702)
The migration to `importlib.util.find_spec` was not a simple drop-in replacement—a regression was found and fixed (#5161) because the two APIs have different exception behavior. Do not assume the old API can be restored for compatibility; it is being removed in Python 3.14.

**9. The session `Vary: Cookie` header** (GHSA-m2qf-hxjv-5gpq, E017)
Consistent `Vary: Cookie` emission is a security property, not merely a correctness nicety. Changes to when or how this header is set should be reviewed against the security advisory.

**10. `redirect()` defaulting to 303** (#5898, E089)
The default redirect status code was changed to 303 to close a reported issue. If you encounter code that relies on a specific redirect status from `flask.redirect()` without explicitly passing a code, verify it was written after this change.

---

## Appendix: Episode index

- **E001 — Session Cookie Domain Detection Hardened and Cached** (2017-05-14 to 2017-05-14, refactor, evidence: stated): PRs #2282
- **E002 — Subdomain Matching Now Requires Explicit Opt-In** (2018-02-23 to 2018-02-23, feature, evidence: stated): PRs #2635
- **E003 — Document 413 Connection Reset Upload Quirk** (2018-04-09 to 2018-04-09, maintenance, evidence: stated): PRs #2662
- **E004 — Improve Type Signatures for Flask App Decorators** (2022-03-08 to 2022-03-08, maintenance, evidence: stated): PRs #4477
- **E005 — Flask 2.3 Deprecation Wave and Docs Overhaul** (2023-02-10 to 2023-02-23, refactor, evidence: stated): PRs #4968, #4971, #4973, #4980, #4995, #4996, #4997, #4998, #4992
- **E007 — Fix Broken Blinker Link in Docs** (2023-03-08 to 2023-03-11, maintenance, evidence: stated): PRs #5020, #5024
- **E009 — Blueprint Name Validation and Werkzeug URL Migration** (2023-03-11 to 2023-03-11, maintenance, evidence: stated): PRs #5026, #5014
- **E010 — Routine GitHub Actions Dependency Bumps** (2023-04-03 to 2023-04-03, maintenance, evidence: stated): PRs #5039, #5040, #5038
- **E012 — Fix Typo in App Factories Documentation** (2023-04-05 to 2023-04-05, maintenance, evidence: stated): PRs #5037
- **E013 — Flask Werkzeug 2.3 Compatibility and Signal Overhaul** (2023-04-12 to 2023-04-20, migration, evidence: stated): PRs #5053, #5054, #5034, #5058, #5049, #5063, #5071
- **E014 — Flask Docs Cleanup and New Logo Rollout** (2023-04-12 to 2023-04-24, maintenance, evidence: stated): PRs #5029, #5066, #5073, #5077
- **E016 — Add GitHub Codespaces devcontainer for contributors** (2023-04-13 to 2023-04-13, feature, evidence: stated): PRs #4969
- **E017 — Flask 2.3 Release Sprint and Security Fixes** (2023-04-15 to 2023-05-02, maintenance, evidence: stated): PRs #5067, #5072, #5081, #5082, #5083, #5085, #5086, #5101, #5102, #5108
- **E018 — Routine GitHub Actions Dependency Bumps** (2023-05-01 to 2023-05-01, maintenance, evidence: stated): PRs #5105, #5104, #5106
- **E019 — Extend Config File Variables to Accept PathLike Types** (2023-05-14 to 2023-05-14, maintenance, evidence: stated): PRs #5126
- **E020 — Fix FormData.append Syntax in JS Docs** (2023-05-18 to 2023-05-18, maintenance, evidence: stated): PRs #5136
- **E021 — Fix Config Docs to Match from_file API** (2023-05-31 to 2023-05-31, maintenance, evidence: stated): PRs #5140
- **E022 — Routine GitHub Actions Dependency Bump Day** (2023-06-01 to 2023-06-01, maintenance, evidence: stated): PRs #5148, #5149, #5150
- **E023 — Python 3.12 Compatibility: importlib Migration Fix** (2023-06-07 to 2023-06-09, maintenance, evidence: stated): PRs #5154, #5157, #5161
- **E024 — Fix Outdated SQLAlchemy declarative_base Import in Docs** (2023-06-21 to 2023-06-21, maintenance, evidence: stated): PRs #5171
- **E025 — Switch Flask Build Backend to flit_core** (2023-06-27 to 2023-06-27, migration, evidence: stated): PRs #5177
- **E026 — Fix Typo in Error Handling Documentation** (2023-06-30 to 2023-06-30, maintenance, evidence: inferred): PRs #5180
- **E027 — Batch GitHub Actions Dependency Bumps** (2023-07-01 to 2023-07-01, maintenance, evidence: stated): PRs #5183, #5184, #5185, #5186
- **E028 — Fix Missing Flit Description in Tutorial Docs** (2023-07-03 to 2023-07-03, maintenance, evidence: stated): PRs #5182
- **E032 — Flask 3.0: Sansio Split and Deprecation Cleanup** (2023-08-16 to 2023-08-29, refactor, evidence: stated): PRs #5215, #5223, #5127, #5231, #5232, #5238, #5242
- **E033 — Fix Dispatch by Path Docs Example** (2023-08-16 to 2023-08-16, maintenance, evidence: stated): PRs #5217
- **E034 — Routine GitHub Actions Dependency Bump Day** (2023-09-05 to 2023-09-05, maintenance, evidence: stated): PRs #5246, #5247, #5248
- **E035 — Fix innerHTML Typo in Docs** (2023-09-24 to 2023-09-24, maintenance, evidence: stated): PRs #5262
- **E036 — Flask 3.0.0 Release with url_for Self Fix** (2023-09-30 to 2023-09-30, maintenance, evidence: stated): PRs #5264, #5257
- **E037 — Fix Broken and Obsolete Documentation Links** (2023-10-06 to 2023-10-07, maintenance, evidence: stated): PRs #5291, #5287
- **E038 — Fix Broken Follow Redirects Doc Example** (2023-10-20 to 2023-10-20, maintenance, evidence: inferred): PRs #5303
- **E039 — Fix Stale Hypercorn Link in Deployment Docs** (2023-10-28 to 2023-10-28, maintenance, evidence: stated): PRs #5313
- **E042 — Switch Flask Linting and Formatting to Ruff** (2023-11-09 to 2023-11-09, maintenance, evidence: inferred): PRs #5331
- **E043 — Fix Incorrect Type Hint for send_file** (2023-11-15 to 2023-11-15, maintenance, evidence: stated): PRs #5336
- **E046 — Minor Fixes: Deps, CLI Typo, macOS Docs** (2023-12-13 to 2023-12-13, maintenance, evidence: stated): PRs #5351, #5344, #5355
- **E048 — Flask 3.0.1 Bug Fix and Type Strictness** (2024-01-15 to 2024-01-18, maintenance, evidence: stated): PRs #5382, #5377, #5383, #5386
- **E050 — Flask 3.0.2 Bug Fix Release** (2024-02-03 to 2024-02-03, maintenance, evidence: stated): PRs #5389, #5393, #5403
- **E053 — Flask Project Files Modernization Sync** (2024-04-07 to 2024-04-07, maintenance, evidence: stated): PRs #5457
- **E054 — Flask 3.0.3: FIPS Fix and Sans-IO Cleanup** (2024-04-07 to 2024-04-07, maintenance, evidence: stated): PRs #5460, #5270, #5461
- **E056 — Fix Stale Documentation URL in JavaScript Example** (2024-05-02 to 2024-05-02, maintenance, evidence: stated): PRs #5475
- **E057 — Dependency Bumps and Python 3.13 CI Testing** (2024-05-06 to 2024-05-11, maintenance, evidence: inferred): PRs #5473, #5476, #5481
- **E059 — Documentation Clarity Fixes for Sessions and Quickstart** (2024-05-25 to 2024-05-25, maintenance, evidence: stated): PRs #5464, #5487
- **E060 — Add Missing Type Annotation to Flask Source** (2024-05-25 to 2024-05-25, maintenance, evidence: inferred): PRs #5485
- **E063 — Add Config Option to Disable Automatic OPTIONS Responses** (2024-06-07 to 2024-06-07, feature, evidence: stated): PRs #5496
- **E066 — Fix Typo in Waitress Deployment Docs** (2024-07-11 to 2024-07-11, maintenance, evidence: stated): PRs #5522
- **E067 — Add UTF-8 Encoding Parameter to open_resource** (2024-07-11 to 2024-07-11, feature, evidence: stated): PRs #5526
- **E070 — Changelog Typo and Link Fixes** (2024-10-18 to 2024-10-22, maintenance, evidence: stated): PRs #5609, #5618
- **E071 — Drop Python 3.8, Bump Deps, New Cookie and Limit Features** (2024-10-18 to 2024-11-01, feature, evidence: stated): PRs #5615, #5620, #5623, #5624, #5626, #5499
- **E072 — Fix Tutorial and Example Compatibility Breakages** (2024-11-02 to 2024-11-02, maintenance, evidence: stated): PRs #5627
- **E073 — Flask 3.1.0 Release: Security and Routing Fixes** (2024-11-06 to 2024-11-13, feature, evidence: stated): PRs #5599, #5630, #5632, #5633, #5634, #5637, #5640
- **E074 — Fix Generic Session Bases After Python 3.8 Drop** (2024-11-13 to 2024-11-13, maintenance, evidence: stated): PRs #5638
- **E075 — Flask 3.2 Deprecation Cleanup and Type Fix** (2024-11-23 to 2024-11-24, maintenance, evidence: stated): PRs #5648, #5649, #5647
- **E076 — Documentation Cleanup and Corrections Sprint** (2025-03-29 to 2025-03-29, maintenance, evidence: stated): PRs #5650, #5671, #5695, #5701
- **E077 — CLI Help Fix, Typing Cleanup, Async Response Types** (2025-03-29 to 2025-03-30, maintenance, evidence: stated): PRs #5674, #5700, #5659
- **E078 — Drop Deprecated pkgutil.get_loader Test Coverage** (2025-03-29 to 2025-03-29, maintenance, evidence: stated): PRs #5702
- **E079 — Migrate to uv, drop EOL Pythons, release 3.1.1** (2025-05-12 to 2025-05-13, maintenance, evidence: stated): PRs #5727, #5730, #5731
- **E080 — Fix Broken Contributing Link in Docs** (2025-05-20 to 2025-05-20, maintenance, evidence: stated): PRs #5737
- **E081 — Drop SLSA Provenance for PyPI Native Attestation** (2025-06-08 to 2025-06-08, maintenance, evidence: stated): PRs #5754
- **E082 — Switch Project Logo from PNG to SVG** (2025-06-09 to 2025-06-09, maintenance, evidence: stated): PRs #5757
- **E083 — Context Lifecycle Fixes Across Test Client and Async** (2025-08-18 to 2025-08-19, incident-response, evidence: stated): PRs #5797, #5777, #5799
- **E084 — Flask 3.1.2: Decorator Polish and Docs Cleanup** (2025-08-18 to 2025-08-19, feature, evidence: stated): PRs #5723, #5742, #5798, #5736, #5800
- **E086 — Merge Flask App and Request Contexts Into One** (2025-09-19 to 2025-09-19, refactor, evidence: stated): PRs #5812
- **E087 — Quick Documentation Typo Fixes** (2025-10-14 to 2025-10-14, maintenance, evidence: stated): PRs #5829
- **E088 — Pass AppContext Through Flask Dispatch Methods** (2025-11-17 to 2025-11-17, refactor, evidence: stated): PRs #5818
- **E089 — Flask Housekeeping: Redirect, Deprecations, and Fixes** (2026-01-25 to 2026-01-25, maintenance, evidence: stated): PRs #5898, #5808, #5844, #5865, #5899
- **E090 — Documentation Corrections: JSON Errors, Gevent, Instance Folder** (2026-01-25 to 2026-01-28, maintenance, evidence: stated): PRs #5827, #5900, #5903
- **E091 — Flask 3.1.3: Teardown Robustness and OPTIONS Fix** (2026-02-12 to 2026-02-20, feature, evidence: stated): PRs #5917, #5924, #5928
- **E093 — Remove Invalid Unicode Host Header Test** (2026-03-24 to 2026-03-24, maintenance, evidence: stated): PRs #5962
- **E094 — Fix Case-Insensitive Autoescape Extension Matching** (2026-05-02 to 2026-05-02, maintenance, evidence: stated): PRs #6013
- **E-MAINT — Routine automated maintenance** (2023-03-01 to 2026-03-08, maintenance, evidence: stated): PRs #5006, #5005, #5025, #5041, #5059, #5187, #5211, #5212, #5213, #5329
