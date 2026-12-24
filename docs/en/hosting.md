# Hosting Tokenwise

[Türkçe](../hosting.md)

This version runs as a GitHub App:

- Every push to the default branch scans the repository (RepoDoctor) and adds to its health history.
- Every pull request, drafts included, gets a risk report as a comment (ReleaseGuard). Later pushes update that comment instead of adding a new one.
- "AI ile düzelt" (fix with AI) on a finding in the dashboard makes the Agent prepare a change. When an owner of the organization approves it, the change is pushed to a `tokenwise/fix-N` branch and a draft PR is opened. The main branch is never written to.

The dashboard and the pull request comments are in Turkish for now. Button names below are given as they appear, with their meaning.

The parts:

| Service | Command | What it does |
| --- | --- | --- |
| `db` | PostgreSQL 16 | All data and the job queue (no Redis needed) |
| `web` | `tokenwise server web` | Webhooks, sign-in with GitHub, dashboard and API |
| `worker` | `tokenwise server worker` | Scans, PR comments, suggested fixes and pushes |

## 1. Create the GitHub App

On GitHub, go to **Settings → Developer settings → GitHub Apps → New GitHub App**.

- **Homepage URL:** `https://tokenwise.example.com`
- **Callback URL:** `https://tokenwise.example.com/auth/callback`
- **Webhook URL:** `https://tokenwise.example.com/webhooks/github`
- **Webhook secret:** a long random value (`GITHUB_WEBHOOK_SECRET`)
- **Repository permissions:**
  - Contents: *Read and write* (to clone, and to push the `tokenwise/fix-N` branch)
  - Pull requests: *Read and write* (to open draft PRs)
  - Issues: *Read and write* (to write PR comments)
  - Metadata: *Read-only*
- **Subscribe to events:** Push, Pull request (installation events arrive anyway)

Then note down:

- App ID
- Client ID
- Client secret (generate a new one)
- Private key: a `.pem` file is downloaded.

## 2. The server

You need a Linux machine with Docker and Docker Compose.

```bash
git clone https://github.com/Tugbacevikk/tokenwise && cd tokenwise
cp .env.server.example .env.server        # fill it in
cp ~/Downloads/<app>.private-key.pem github-app.pem
chmod 600 github-app.pem .env.server

# docker compose's own variables (.env):
echo "POSTGRES_PASSWORD=$(python3 -c 'import secrets; print(secrets.token_urlsafe(24))')" > .env
echo "DOCKER_GID=$(stat -c %g /var/run/docker.sock)" >> .env

# the worker's folder: the same path on the host and in the container
sudo mkdir -p /var/lib/tokenwise/work && sudo chown 10001:10001 /var/lib/tokenwise/work

docker pull python:3.12-slim              # the image checks run in
docker compose up -d --build
curl -s localhost:8000/healthz            # {"ok": true, "jobs": {...}}
```

Put a reverse proxy with TLS in front of it. With Caddy that is:

```
tokenwise.example.com {
    reverse_proxy 127.0.0.1:8000
}
```

`web` creates the tables when it starts. To do it by hand, run `tokenwise server migrate`.

To check the setup:

```bash
docker compose exec worker tokenwise server doctor
```

It tries, in order: the database connection and tables, the secrets, the GitHub App (it sends a request signed with the key and reads the event subscriptions and permissions), Docker, the check image, and whether the work folder can be seen from a container. If a step fails, it says what to do. Its output follows the computer's language; `TOKENWISE_LANGUAGE=en` fixes it.

## 3. First use

1. Press **Install** on the GitHub App's page and choose an account or organization. Whoever installs it becomes the **owner** of that organization in Tokenwise. A personal account counts as an organization with one member.
2. The worker reads the repositories and their default branches and scans each once.
3. Open `https://tokenwise.example.com` and press **GitHub ile giriş yap** (sign in with GitHub). Other people with access to the same installation are added as **members** when they sign in.
4. Before fixes can be requested, the owner enters a model key under **Model ayarları** (model settings). Scans and risk reports call no model and need no key.

## Trying it on your own computer first

You can try everything on your own machine through a temporary HTTPS tunnel before renting a server. On Windows, do this inside WSL 2 with Docker Desktop's WSL integration turned on.

1. **Open the tunnel:** run `cloudflared tunnel --url http://localhost:8000` and note the `https://….trycloudflare.com` address it prints. The address changes every time the tunnel starts; when it does, repeat steps 2 and 3.
2. **Create the GitHub App** as in section 1, with the tunnel's address in the callback and webhook URLs.
3. **Enter the settings:** set `TOKENWISE_PUBLIC_URL` in `.env.server` to the tunnel's address. Run `docker compose up -d --build` and `docker compose exec worker tokenwise server doctor`; every line should say `ok`. Then run `docker compose exec web tokenwise server selftest`. It reaches the server the way GitHub does, through the tunnel, and checks the tunnel, the webhook, the webhook address in the App, sign-in and the worker. When the tunnel's address changes, run this first.
4. **Create a test repository:** an empty private one in your own account with this `app.py`:

   ```python
   import subprocess


   def run(cmd):
       return subprocess.call(cmd, shell=True)
   ```

   and this `tokenwise.toml`:

   ```toml
   [tokenwise]
   check = "{python} -c 'import app'"
   ```

5. Install the App on that repository only and go through this table in order:

| # | Do this | You should see |
| --- | --- | --- |
| 1 | Install the App | The repository appears in the dashboard within seconds, with a health score and a finding that `subprocess.call` runs a command through a shell |
| 2 | Sign in with GitHub in the dashboard | Your user name and "Sahip" (owner) at the top left |
| 3 | Push a commit to `main` | A new scan arrives soon after, without pressing **Şimdi tara** (scan now); the health chart gets a bar |
| 4 | Open a branch, change something, open a **draft** PR | A ReleaseGuard risk report appears as a comment |
| 5 | Push another commit to that branch | No new comment; the existing one is updated |
| 6 | Enter an Anthropic key under **Model ayarları**, then press **AI ile düzelt** on the finding | The suggestion and its diff appear under "Düzeltmeler" (fixes); the check says "geçti" (passed) |
| 7 | Press **Onayla ve taslak PR aç** (approve and open a draft PR) | A draft PR from `tokenwise/fix-1` opens on GitHub; `main` does not change |
| 8 | Press **Yok say** (ignore) on a finding, then scan | The finding stays in the ignored list and is not opened again |
| 9 | On a new branch add `def parse(x): return eval(x)` to `app.py` and open a PR | The comment has a RepoDoctor section with the `eval()` finding marked **yeni** (new) |
| 10 | In the dashboard: **PR riskleri → Ayrıntı → Agent'a yaptır** (PR risks, details, let the Agent do it), then approve | The draft PR goes to this PR's branch, not to `main` |
| 11 | Merge the `tokenwise/fix-1` PR of step 7 on GitHub | The fix becomes "Birleştirildi" (merged), then "Doğrulandı" (verified) when `main` has been scanned |
| 12 | Uninstall the App | The organization disappears from the dashboard; `docker compose exec db psql -U tokenwise -c "select count(*) from repositories"` gives 0 |

If a step does not work as described, keep the output of `docker compose logs worker --tail 50`.

## Security notes

- **A repository's `tokenwise.toml` is untrusted input.** The server takes only `check`, `check_timeout` (at most 900 s), `extensions`, `ignore_dirs`, `focus_lines` and `max_files` from it. The model provider, its address, the sandbox, the image and the network setting are the server's decision.
- **The check command runs only in a container.** The container has no network, a read-only system, no capabilities, and limits on CPU, memory and processes. It sees a temporary copy of the repository. If Docker cannot be reached, the check counts as "skipped", not "failed", and the suggestion is shown with that information.
- **Access to the Docker socket is equal to root on the host.** Run the worker on a machine or virtual machine used for nothing else. See "Production layout" below.
- **The check never runs as root.** The container runs as the worker's own user, or as `nobody` (65534) if the worker is root. The number of open files is limited to 1024.
- **Model keys** are stored encrypted with `TOKENWISE_SECRET_KEY` and the API never returns them. If you change this key, stored keys can no longer be read and owners have to enter theirs again.
- **GitHub tokens** are kept in memory for the hour they live at most. Git gets them as an HTTP header for one command; they are not written into the remote address or `.git/config`. Error messages mask them.
- **Membership is checked on every API request.** Records of another organization come back as "not found" (404). Approving or rejecting a fix and changing the model settings need an owner. Requests that change something must carry the header `X-Tokenwise: 1`, so forms sent from other sites do nothing.
- **When the App is uninstalled**, all data of that organization is deleted: repositories, findings, PR reports, fixes, cost records and jobs.

## Production layout

The worker is the only part that runs customer code (a project's check command), so it lives behind its own trust boundary:

| Machine | Runs | Access |
| --- | --- | --- |
| Web machine | `web`, PostgreSQL | Open to the internet (443). No Docker socket. |
| Worker virtual machine (one or more) | `worker`, Docker | Outgoing only, to PostgreSQL and GitHub. Nothing connects in. No other service. |

- **gVisor** puts a user-space kernel between the checks and the host's kernel, which makes escaping from a container much less likely. To install it:

  ```bash
  # on the worker machine
  curl -fsSL https://gvisor.dev/archive.key | sudo gpg --dearmor -o /usr/share/keyrings/gvisor.gpg
  echo "deb [signed-by=/usr/share/keyrings/gvisor.gpg] https://storage.googleapis.com/gvisor/releases release main" \
    | sudo tee /etc/apt/sources.list.d/gvisor.list
  sudo apt update && sudo apt install -y runsc
  sudo runsc install && sudo systemctl restart docker
  ```

  Current instructions: https://gvisor.dev/docs/user_guide/install/ . Then write `TOKENWISE_SANDBOX_RUNTIME=runsc` in `.env.server`. `tokenwise server doctor` checks that the runtime is registered in Docker.
- **Rootless Docker:** the Docker service can run without root too, so taking over the socket does not give root on the host. In that case mount the user's socket into the worker instead of `/var/run/docker.sock`.
- **Database user:** give the worker its own PostgreSQL user with access to Tokenwise's tables only, not a superuser.

## Reliability

- **Repeated webhooks:** each delivery's `X-GitHub-Delivery` id is stored in the same transaction as the event's effects. An event GitHub sends again does nothing; a delivery that was interrupted is processed again. The ids are kept for 30 days.
- **Events out of order:** push and PR jobs carry the time of the event. A waiting job always holds the newest input, and an older event that arrives late is skipped.
- **Nothing runs twice at once:** scans of one repository, reports of one PR and work on one fix never overlap.
- **Heartbeat:** a running job reports every minute that it is alive. After 10 minutes of silence the worker is taken to be down and the job goes back to the queue.
- **Lost database connection:** the worker keeps running and tries to reconnect, waiting a little longer after each failure (a minute at most). The job it was working on goes back to the queue at once, not after 10 minutes.
- **A newer job with the same key:** when a failed scan goes back to the queue, a newer push may already be waiting. The old job is then closed as replaced, and the new one does the work on the newest commit.
- **Lease:** a job gets a new number each time it is taken. If it was given to another worker, the old one notices at its heartbeat or at the check right before every step that touches the outside (push, opening a PR, comment, record) and stops; it cannot write its result either. The short gap between that check and the GitHub call is harmless, because those calls are safe to repeat.
- **Shared rate limit:** requests per minute are counted in PostgreSQL, so several web processes share one counter. If the database cannot be reached, each process counts in its own memory.
- **Safe retries:** a retried job finds and reuses the same PR comment and the same draft PR.
- **Outdated suggestions:** on approval the suggestion is compared with the main branch as it is then. If the file has changed meanwhile, the fix becomes "Güncel değil" (outdated) and a new suggestion is requested.
- **Sessions** last 24 hours. Membership is read from GitHub at every sign-in, so someone removed from the GitHub organization loses access within a day. "Tüm cihazlarda çıkış yap" (sign out everywhere) ends all sessions of a person.

## Backups

`docker compose up` also starts the `backup` service. It takes a `pg_dump` every day into `./backups`, keeps it only after `pg_restore --list` could read it, and deletes those older than 14 days. A broken backup never replaces a good one.

- **A backup right now:** `docker compose run --rm -e BACKUP_EVERY=0 backup`
- **A copy elsewhere:** backups on the same disk are lost with the machine. Copy `./backups` somewhere else every day (for example `rclone sync ./backups remote:tokenwise-backups`).
- **Restoring:**

  ```bash
  docker compose stop web worker
  docker compose exec -T db dropdb -U tokenwise tokenwise
  docker compose exec -T db createdb -U tokenwise tokenwise
  docker compose exec -T db pg_restore -U tokenwise -d tokenwise --no-owner < backups/tokenwise-YYYYMMDD-HHMMSS.dump
  docker compose start web worker
  ```

  Model keys in a restored database can be read only with the same `TOKENWISE_SECRET_KEY`. Keep that key somewhere other than the backups.
- **Try restoring:** once a month, restore a backup into an empty database and run `tokenwise server doctor`. Do not trust a backup that has never been tried.

## Monitoring

With `TOKENWISE_METRICS_TOKEN` set, `GET /metrics` gives these in Prometheus format (the request needs the header `Authorization: Bearer <token>`):

- jobs by kind and state,
- jobs that failed in the last hour,
- average duration of a job,
- how long the oldest waiting job has waited,
- webhooks received in the last hour,
- fixes by state.

Suggested alerts:

- `tokenwise_oldest_queued_job_seconds > 600`: the worker cannot keep up or is not running.
- `tokenwise_jobs_failed_last_hour > 5`: something is wrong with GitHub or Docker.

## Variables

| Variable | Required | Meaning |
| --- | --- | --- |
| `DATABASE_URL` | yes | `postgresql://user:password@host:5432/db` |
| `TOKENWISE_SECRET_KEY` | yes | At least 32 characters; encrypts the model keys |
| `TOKENWISE_PUBLIC_URL` | yes | The dashboard's address |
| `GITHUB_APP_ID`, `GITHUB_CLIENT_ID`, `GITHUB_CLIENT_SECRET`, `GITHUB_WEBHOOK_SECRET` | yes | The GitHub App |
| `GITHUB_PRIVATE_KEY` or `GITHUB_PRIVATE_KEY_PATH` | yes | The App's PEM key |
| `TOKENWISE_SANDBOX_IMAGE` | no | Image for the checks; default `python:3.12-slim` |
| `TOKENWISE_SANDBOX_RUNTIME` | no | `runsc` = gVisor; empty = Docker's default |
| `TOKENWISE_METRICS_TOKEN` | no | Bearer token for `/metrics`; without it that address does not exist |
| `TOKENWISE_MAX_USD_PER_FIX` | no | The most one AI fix may spend with the organization's key (USD). Default `0.5`; `0` = no limit. A repository's `tokenwise.toml` cannot raise it |
| `TOKENWISE_SCAN_TOOLS` | no | Default `ruff,bandit`; also `coverage` (reads the repository's `coverage.json` / `coverage.xml`) |
| `TOKENWISE_ALLOWED_MODEL_URLS` | no | OpenAI-compatible addresses owners may choose; empty = Anthropic only |
| `TOKENWISE_WORK_DIR` | worker | Folder for clones and check copies. Must be at the same path on the Docker host |

## Scale

- More workers: `docker compose up -d --scale worker=3`. Jobs are taken with `FOR UPDATE SKIP LOCKED`, so no two workers get the same one.
- If a worker process crashes, its job goes back to the queue after 10 minutes. If only the database connection is lost, it goes back at once (see Reliability).
- This is tested against a real PostgreSQL (`tests/test_server_load.py`): 8 workers and 300 events, a burst of 50 webhooks, a worker killed in the middle of a job, a lost connection and a stopped database.
- A failed job is retried 3 times with growing pauses. If a newer version of the same job is waiting, the old one is not retried.
- Several pushes in a row to one branch become one scan; several pushes to one PR become one report.
