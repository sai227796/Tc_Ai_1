# TrustCode AI test report

## Scope and results

Counts below exclude the separate historical 35-prompt campaign in LIVE-RESULTS.md.

| Check before cleanup | Total | Passed | Failed | Skipped |
| --- | ---: | ---: | ---: | ---: |
| Native pytest including actual Docker execution | 42 | 42 | 0 | 0 |
| Same suite inside Compose | 42 | 42 | 0 | 0 |
| Compose web proxy to sandbox, one case per language | 5 | 5 | 0 | 0 |
| Live follow-up Python program, generated cases | 3 | 3 | 0 | 0 |
| Independently supplied boundary checks | 4 | 4 | 0 | 0 |
| Deliberately incorrect first squaring program | 5 | 1 | 4 | 0 |
| Same program after one automatic correction | 5 | 5 | 0 | 0 |

These rows count repeated executions separately. Four mismatches were deliberately induced to check error detection. The repair test passed. Browser and diagnostic checks below are reported separately.

Edge passed desktop, tablet and mobile checks at 1440, 768 and 390 pixels, analytics, a real playground print of 42 and the comparison fixture. Live charts and filters matched the three Compose history entries. A fresh two-turn chat explained batching with a random capacity of 24, retained that number in the Python follow-up and showed 3 total, 3 passed, 0 failed. The four extra inputs were 0, 24, 25 and 167. The browser test removed its own temporary chat. The independent repair check substituted only the initial broken program. The model generated a fix and Docker reran all five cases.

## Provider and performance

A historical demo log recorded the provider rate-limit error. It did not preserve the specific quota metric or the friend's response. The configured model lookup and a short live request succeeded (26 reported tokens). Project-specific remaining quota was unavailable. The precise minute, daily or token limit cannot be reconstructed. See [provider rate limits](https://ai.google.dev/gemini-api/docs/rate-limits).

Previously one chat could trigger analysis, generation, test design, reviews and refinements while only incoming HTTP requests were limited. The SDK now gets one attempt per app-controlled call. A single-process queue limits pending work, with a rolling 10 attempts per minute by default. Short retry hints and temporary failures use bounded retries with exponential backoff. Unspecified 429s trigger a cooldown. Explicit daily or zero-quota failures stop retries and show a quota message. Optional fallback is limited to 404/503 and was tested with mocks. There is no automatic quota upgrade.

Eight simultaneous identical mocked calls made one upstream call (87.5% fewer than eight separate calls). Changing history made a second call. Network loss, timeouts, a temporary 429, daily exhaustion, partial responses, service recovery and queue saturation were exercised with mocks. Cache entries expire on access after 120 seconds by default. Actual Docker verification is never cached. Savings depend on repeated identical context. Token accounting uses returned usage metadata and cannot predict project-wide spend.

The production frontend now serves prebuilt assets via Nginx with static asset caching and compression. The local Docker image listing fell from 769 MB to 108 MB. Analytics selects message data without constructing complete conversation objects. No controlled page-load timing comparison was made.

## Security and limitations

Docker isolation tests checked non-root UID 65534, a read-only root, no external network interfaces, no effective capabilities, no privilege escalation, no Docker socket and no provider, runner or database secrets inside executed programs. The runner sets 512 MB, one CPU and 64 processes per container. Timeout, syntax failure, runtime errors, wrong answers, invalid requests and incomplete evidence were tested. Missing results cannot qualify for full verification. A failed compile is labeled as unexecuted. Model-generated expectations still need human review.

This is a local single-user demonstration. History is shared, the privileged runner controls the Docker socket and only one sandbox batch runs at a time. Do not expose it publicly. Only Python, JavaScript, Java, C and C++ execute. The service uses one API process and a process-local cache and rate limiter. Compose uses its own PostgreSQL volume. The older .pg cluster is preserved separately. No cross-machine restore or public deployment was attempted.


## Post-cleanup acceptance

Compose rebuilt and force-recreated the web, API, runner and database containers while retaining the PostgreSQL volume. HTTP 200, provider configuration, Docker readiness and all three Compose conversations were confirmed. A new live Python review succeeded in 1,375 ms and the identical repeat succeeded in 29 ms. This is one timing sample. The browser layout checks were completed before cleanup. The same built UI was checked over HTTP afterward.

| Post-cleanup checks | Total | Passed | Failed | Skipped |
| --- | ---: | ---: | ---: | ---: |
| Docker regression suite (19.89 seconds) | 42 | 42 | 0 | 0 |
| Five language executions via the web proxy | 5 | 5 | 0 | 0 |

The two tables together contain 153 individual test executions, 149 passing and 4 intentional mismatches before repair. All 47 final checks passed. This counts repeat runs and does not imply 153 unique tests.

## Storage and recovery

Recursive logical file sizes include hidden files and Git metadata, excluding Docker Desktop image and volume storage. The initial scan counted 59,370 files and 1,756,882,460 bytes. Most files came from .venv (43,659), frontend (10,854 including dependencies) and .npmtool (3,737). After cleanup there are 1,102 files using about 774.05 MB including the 638,237,426-byte recovery ZIP. Without the ZIP there are 1,101 files using about 135.81 MB. Logs, models, original database, credentials, manifests, history and source remain. Only generated dependency trees, local helper binaries, package tarball, caches, node path hint and frontend build output were removed.

Before deletion, trust-recovery.zip passed CRC validation for 59,357 entries. Selected files were checked against archive paths and lengths. The archive contains private history, code, models, dependencies, a Compose pg_dump and a Windows user-protected config.dpapi. Keep it private. Git metadata is excluded. Extract to an empty private directory for recovery, never over live data. Restore selected dependency directories to the same original path for native tooling. Use pg_restore with a separate empty PostgreSQL database to inspect the Compose dump. Windows ConvertTo-SecureString can read config.dpapi under the original Windows account on this machine. The live .env is unchanged. A full disaster-recovery restore has not been tested.

Use the Docker setup in README.md. The previous native launcher requires restored or reinstalled dependencies.
