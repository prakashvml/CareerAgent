# Vendor-neutral job search pipeline

A local-first scaffold for collecting job postings, evaluating fit against a verified resume and preferences, and drafting tailored application materials. It uses Markdown, YAML-compatible configuration, Python's standard library, POSIX shell, and universal `AGENTS.md` instructions. It does not submit applications or require a particular AI vendor, CLI, or CI provider.

## Initialize and personalize

This directory is a Git repository. To initialize a fresh copy or repair missing Git metadata, run:

```sh
git init
```

1. Replace placeholders in `profile/master-resume.md` with accurate, verified facts. Remove unused sections. Never put invented example claims in the source resume.
2. Edit `profile/preferences.yaml`: configure target titles, locations, remote preference (`remote`, `hybrid`, `onsite`, or `any`), minimum salary and currency, required keywords, dealbreakers, and enabled feeds. The starter file uses JSON syntax, which is also valid YAML and can be parsed with Python's standard library. For general YAML syntax, install PyYAML (`python3 -m pip install pyyaml`).
3. Read `AGENTS.md`. It defines the scoring weights, 80-point threshold, anti-hallucination rules, deduplication, output format, and processing lifecycle.

## Fetch postings

Run:

```sh
python3 scripts/fetch_jobs.py
```

The fetcher supports:

- `greenhouse`: public Greenhouse board API (`board_token` is the board slug)
- `lever`: public Lever postings API (`site` is the site slug)
- `rss` or `atom`: generic RSS/Atom feeds (`url`)
- `json`, `api`, or `webhook`: a generic JSON GET endpoint (`url`, optional `items_key`)

Greenhouse and Lever examples are included but disabled until configured. Each enabled feed can include `auth_env: "ENV_VAR_NAME"`; if set in the environment, its value is sent as a bearer token and is never written to disk. Do not commit secrets. Generic APIs should return a list of jobs or an object whose `items_key` points to a list. A provider that requires POST webhooks can be integrated by adding a small adapter in `fetch_jobs.py`.

The fetcher deduplicates using existing application URLs, IDs, and company/title metadata, plus files already in `incoming_jobs/`. New postings are written as Markdown. It reports per-feed errors and exits nonzero if any enabled feed fails.

## Run any agent

`AGENTS.md` is the shared instruction file. Point any LLM agent, coding CLI, or custom automation runner at that file and the repository contents. Set `AGENT_CMD` to a shell command that accepts the instructions path as its first argument. For example, adapt this pattern to your installed tool:

```sh
AGENT_CMD='your-agent --instructions-file' scripts/run_agent.sh
```

The runner fetches postings, creates a new `applications/YYYY-MM-DD` branch, passes the absolute `AGENTS.md` path to the configured command, and stages resulting changes. If `AGENT_CMD` is unset, a visible placeholder command runs to demonstrate the argument; set the variable to perform real evaluation. The runner does not commit, push, or submit applications. Review `git diff --cached` before committing. If the day's branch already exists, it stops rather than silently reusing it.

## Schedule it

Run locally, from cron, GitHub Actions, GitLab CI, or another runner. These are examples only; configure secrets and permissions in your chosen platform.

Example cron entry (edit paths and agent command for your environment):

```cron
0 8 * * 1-5 cd /path/to/CareerAgent && AGENT_CMD='your-agent --instructions-file' scripts/run_agent.sh
```

In CI, check out the repository, install Python 3, set `AGENT_CMD` and any feed credentials as protected environment variables, then invoke `scripts/run_agent.sh`. Keep credentials out of logs and commits. A scheduled job should use a fresh checkout or provide an explicit branch-collision policy.

## Output and privacy

Eligible roles (score 80 or above, with no dealbreaker) receive an application folder containing `job-description.md`, `fit-analysis.md`, `resume.md`, and `outreach.md`. The agent deletes each successfully evaluated input from `incoming_jobs/`; failed evaluations stay available for retry. `incoming_jobs/`, `.env`, and Python cache files are ignored by Git. Review all generated content for accuracy before using it.
