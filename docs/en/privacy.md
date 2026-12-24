# Tokenwise (hosted): personal data and retention

[Türkçe](../privacy.md)

> **DRAFT.** This describes what the code does today. Before it is published as a privacy
> notice, a lawyer has to review it and fill in the controller's name and address, how to make a
> request, and the legal basis for transfers abroad. Those places are marked `[...]`.

This covers only the **hosted** version (GitHub App and dashboard). The `tokenwise` command and
the local page on your own computer send no data to a Tokenwise server.

## Controller

`[Name, address, contact]`

## Which data, from where, for what

| Data | Source | Purpose | Stored in |
| --- | --- | --- | --- |
| GitHub user id (number) and user name | Sign-in with GitHub | Signing in, knowing who belongs to which organization, showing who requested or approved a fix | `users`, `members` |
| Session | Created at sign-in | Staying signed in | A cookie in the browser; on the server only a hash of it, for 24 hours |
| Organization or account name and id, installation id | Installing the GitHub App | Knowing whose repository it is | `organizations` |
| Repository names, default branch | GitHub | Scanning and showing them in the dashboard | `repositories` |
| Findings: file path, line number, rule, short description | Scanning the code | Health score and the list of priorities | `findings`, `scans`, `snapshots` |
| PR risk reports | Examining the change of a PR | PR comment and dashboard | `pull_requests` |
| Suggested and approved fixes: the changed files' **content before and after** | The Agent's suggestion | Showing it before approval, opening a draft PR | `fixes` |
| Model use: model name, number of tokens, cost, who asked | Calls of the Agent | Showing the organization its cost | `model_usage` |
| Model API key | Entered by the organization's owner | So that the Agent works on that organization's account | `organizations.model_key`, **encrypted**; never shown again, not part of the export |
| Logs | The server | Finding errors | Server logs; keys and tokens are masked |

**Source code:** for a scan, a PR report or a fix, the repository is copied to a temporary folder
on the server for as long as the job runs and then deleted. The code itself is not written to the
database, only the findings above and the content of the files a suggested fix changes.

**Transfer to an AI provider:** when "AI ile düzelt" (fix with AI) or "Agent'a yaptır" (let the
Agent do it) is used, the content of the files concerned goes to the provider the organization
chose, with the key it entered (Anthropic or an allowed OpenAI-compatible address). These
providers may be abroad. `[Legal basis for the transfer and links to the providers' policies]`.
Scans and PR risk reports send nothing to any model.

**Cookies:** only the session cookie and a security cookie that lives 10 minutes during sign-in.
No advertising, analytics or tracking cookies.

## How long it is kept

| Record | How long | How it is deleted |
| --- | --- | --- |
| An organization and everything under it (repositories, scans, findings, PR reports, fixes, model use, memberships) | As long as the GitHub App is installed | All of it, as soon as the App is uninstalled |
| Records of one repository | Until it is removed from the App | When it is removed |
| Sessions | 24 hours | Hourly cleanup after they expire; at once with "Çıkış yap" (sign out) |
| A user who belongs to no organization and has no session | 30 days | Hourly cleanup |
| Finished and failed jobs | 30 days | Hourly cleanup |
| Webhook delivery ids (to recognise repeats) | 30 days | Hourly cleanup |
| Ids of removed installations (to ignore late events) | 90 days | Hourly cleanup |
| Database backups | 14 days | `deploy/backup.sh` deletes old ones |
| Server logs | At most 5 × 10 MB per service; the oldest go first (days to weeks, depending on traffic) | The `x-logging` setting in `docker-compose.yml` |

These periods hold for the deployment in this repository's `docker-compose.yml`. With a different
one (another log system, other `BACKUP_KEEP_DAYS`) this text has to be adapted. The periods are
`RETENTION_DAYS` in `tokenwise/server/db.py`; the worker cleans up about once an hour.

## Rights and how to use them

- **A copy of the data:** an owner downloads everything stored for the organization, except the
  API key, under *Model ayarları → Veriler → Verileri indir (JSON)* (model settings, data,
  download data).
- **Deleting your own record:** *Hesabımı sil* (delete my account) in the dashboard. User name,
  sessions and memberships are deleted. Fixes and model use that person requested stay with the
  organization but are no longer linked to the person.
- **Deleting all data of an organization:** uninstall the GitHub App.
- **Backups:** deleted data is gone from the backups after 14 days at the latest.
- `[Other rights under the applicable law and how to make a request]`

## Security measures (summary)

Model keys are stored encrypted. Session cookies are `HttpOnly`, `Secure` and use the `__Host-`
prefix. Organization membership is checked on every API request. Webhook signatures are verified.
Customer code runs in a Docker container without network, with a read-only system and limited
resources (details: [hosting.md](hosting.md)).
