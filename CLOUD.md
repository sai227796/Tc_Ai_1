# TrustCode AI on Vercel

The deployment uses Vite, FastAPI, PostgreSQL and Vercel Sandbox. Docker Compose remains for local installations. The production build is a manual file deployment and does not follow pushes to GitHub.

## Configuration

Use a free Hobby project with Fluid compute and OIDC enabled. Deploy the repository root using vercel.json. Do not upload .env, local logs, native data, Git metadata or backups. Use the Vercel dashboard for private production variables.

- DEMO_PASSWORD_SHA256 is the lowercase SHA-256 digest of a random 24-byte secret encoded as 48 uppercase hex characters, hashed as text without a trailing newline. Never use a human-chosen low-entropy password. Keep the plaintext private.
- DATABASE_URL should be a fresh Neon pooled PostgreSQL connection using TLS. The application creates the conversation table on the first authorized history request. Existing local data is never imported.
- GEMINI_API_KEY is server-only. Confirm the AI project has billing disabled before enabling live requests. Optionally set GEMINI_MODEL.
- Rebuild after changing variables. Sessions expire after 12 hours. Clearing cookies loses access to previous conversations. Old rows remain in PostgreSQL until deleted. This is suitable for a restricted demo, not a multi-user account system.

## Verification

Check the login page, unsigned API denial, playground and comparison results. Each case runs inside a disposable sandbox. Only trusted package installation precedes network shutdown. No compiler snapshot is required. Tool installation can take time. Large batches may exceed the function deadline. Monitor free limits. Expired or incomplete runs do not count as passing results.

The Docker suite passed 42 tests and 5 language checks from the original GitHub clone. Session isolation was checked separately using disposable SQLite. Cloud testing ran all five languages plus an Edge playground and positive and negative output checks. Production acceptance passed with Neon Free PostgreSQL 17 and the server-side AI key. Python passed three generated and three independent checks. Debugged JavaScript passed three generated and two independent checks. The follow-up, database reload, session isolation, dashboard charts, rename and deletion were verified. Both programs passed in one generated round. The automatic retry path was not triggered in these two cloud runs. Free-plan usage limits and function deadlines apply.
