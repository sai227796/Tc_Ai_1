# TrustCode AI on Vercel

The deployment uses Vite, FastAPI, PostgreSQL and Vercel Sandbox. Docker Compose remains for local installations. GitHub main deploys to production.

## Configuration

Use a free Hobby project with Fluid compute and OIDC enabled. Deploy the repository root using vercel.json. Do not upload .env, local logs, native data, Git metadata or backups. Use the Vercel dashboard for private production variables.

- DEMO_PASSWORD_SHA256 is now used solely as the server-side session signing key. Keep its existing high-entropy value to preserve sessions. No password is requested.
- PostgreSQL enforces browser/network hourly and site-wide daily limits in backend/quota.py for POST requests, AI calls and sandbox cases. Session creation is free of database writes. Limits reset on UTC boundaries and do not guarantee provider availability.
- DATABASE_URL should be a fresh Neon pooled PostgreSQL connection using TLS. The application creates the conversation table on the first authorized history request. Existing local data is never imported.
- GEMINI_API_KEY is server-only. Confirm the AI project has billing disabled before enabling live requests. Optionally set GEMINI_MODEL.
- Rebuild after changing variables. Sessions expire after 12 hours. Clearing cookies loses access to previous conversations. Old rows remain in PostgreSQL until deleted. This is suitable for anonymous browser access, not a multi-user account system.

## Verification

Check automatic sessions in two separate browsers, unsigned API denial, playground and comparison results. Each case runs inside a disposable sandbox. Only trusted package installation precedes network shutdown. No compiler snapshot is required. Tool installation can take time. Large batches may exceed the function deadline. Monitor free limits. Expired or incomplete runs do not count as passing results.

The Docker suite passed 42 tests and 5 language checks from the original GitHub clone. Session isolation was checked separately using disposable SQLite. Cloud testing ran all five languages plus an Edge playground and positive and negative output checks. Production acceptance passed with Neon Free PostgreSQL 17 and the server-side AI key. Python passed three generated and three independent checks. Debugged JavaScript passed three generated and two independent checks. The follow-up, database reload, session isolation, dashboard charts, rename and deletion were verified. Both programs passed in one generated round. The automatic retry path was not triggered in these two cloud runs. Free-plan usage limits and function deadlines apply.

## Shared cloud execution

Two FIFO jobs can run at once, with three parallel cases per job. Up to 12 jobs
wait for at most 75 seconds. Chat and playground stream status over SSE. JSON
execution clients keep the original response unless they request text/event-stream.
Waiting leases expire after 20 seconds without polling. Active leases survive
abrupt disconnects for up to 410 seconds. The next transaction clears stale rows.
The function deadline still applies. Busy or interrupted jobs are unverified.

The current UTC day plus the previous 31 days allow 4,000 protected requests,
4,000 AI calls and 4,000 sandbox case reservations independently. Existing shorter
limits still apply. Counting starts with the retained daily data at deployment.
It excludes other projects and cannot measure provider CPU, storage or transfer.
Keep all services on free plans with billing disabled. Provider limits may stop
work earlier. No external queue, worker or scheduled task is required.

## AI scheduling

Cloud chat and refinement persist an owner-scoped PostgreSQL job. A Vercel Queue
wake-up contains a random ID and server authentication proof. Each worker claims the oldest waiting job
under a transaction lock. Queue time is separate from the 205-second workflow.
The limit starts at two and ranges from one to three. Throttling reduces it to
one, then every three completions restore one slot. AI_RPM defaults to ten.
Only transient workflow failures qualify for one delayed requeue. Sandbox and
AI calls retain the existing shared limits, including retries.

Clients can use Prefer respond-async for a 202 job handle. The UI polls the
private jobs endpoint and keeps the current handle in sessionStorage for reload.
DELETE cancels the job. Running provider calls may finish, but cancelled workers
cannot commit. Completion and chat persistence share a transaction. The next
admission or claim clears expired temporary rows. The legacy chat stream and
local Docker path remain available. Keep Vercel Hobby and billing disabled.
