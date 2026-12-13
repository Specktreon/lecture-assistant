# Deploying Lecture Assistant for free

Step-by-step procedure for the setup chosen in
[ADR 0031](../adr/0031-free-hosting.md). Everything here is free. If any screen asks you
to pay or upgrade, stop and ask the project owner.

| Part                                                          | Service                                                          |
| ------------------------------------------------------------- | ---------------------------------------------------------------- |
| Backend (api, ingest, worker), Valkey, Ollama, Whisper, Caddy | One Oracle Cloud "Always Free" Ampere A1 VM, `infra/production/` |
| Postgres + Auth                                               | Supabase cloud, free plan                                        |
| Web app                                                       | Vercel, Hobby plan                                               |
| HTTPS hostname                                                | DuckDNS (free) + Caddy (automatic certificate)                   |
| Emails                                                        | Brevo free SMTP, used by Supabase Auth                           |
| Keep-alive and CI                                             | GitHub Actions                                                   |

Order matters: Supabase first (the backend needs its keys), then the VM, then Vercel
(it needs the backend URL), then the final Auth settings (they need the Vercel URL).

## 1. Accounts (the owner does this; each needs an email, Oracle also a card)

1. **Supabase** (supabase.com): create a project on the free plan. Pick a region close
   to the users (for example Paris, `eu-west-3`). Save the database password.
2. **Oracle Cloud** (oracle.com/cloud/free): create an account. The home region cannot
   be changed later; choose one with Ampere A1 capacity (Frankfurt, Paris, Amsterdam,
   Marseille...). Oracle checks the card but does not charge "Always Free" resources.
   Never click "Upgrade to Pay As You Go".
3. **DuckDNS** (duckdns.org): sign in, create a subdomain, for example
   `my-lectures.duckdns.org`. Point it at the VM's public IP once you have it.
4. **Vercel** (vercel.com): Hobby plan, sign in with GitHub.
5. **Brevo** (brevo.com): free plan; verify the sender email address; create SMTP
   credentials (Settings -> SMTP & API).

## 2. Supabase

1. Project Settings -> API: copy the project URL, the publishable (anon) key and the
   secret (service_role) key.
2. Project Settings -> Database -> Connect: copy the **Session pooler** URI
   (`...pooler.supabase.com:5432`). Replace `postgresql://` with
   `postgresql+asyncpg://` and add `?ssl=require` at the end. Do not use the direct
   host (IPv6-only on the free plan) or the transaction pooler on port 6543 (breaks
   asyncpg). Choose a database password of letters and digits only, so that it needs no
   escaping in the URL or in Docker Compose.
3. Authentication -> Sign In / Providers -> Email: keep email sign-up on (students sign
   themselves up) and **Confirm email** on. Teachers and admins cannot self-register
   anyway: the API decides roles (CLAUDE.md rule 2).
4. Authentication -> Emails -> SMTP settings: enable custom SMTP with the Brevo host,
   port 587, login and SMTP key; sender = the verified Brevo address. Without it,
   Supabase sends only a few emails per hour.
5. Authentication -> URL configuration: Site URL = the Vercel URL (step 4); add
   `https://<vercel-url>/**` to the redirect URLs. Come back after step 4.
6. Compare the remaining Auth settings with `infra/supabase/config.toml` (password
   length, JWT expiry) and copy anything that differs.
7. Project Settings -> JWT signing keys: the current key must be asymmetric (ES256).
   The API rejects tokens signed with the legacy shared secret (HS256), so nobody could
   sign in. If the legacy secret is current, choose "Migrate JWT secret", then "Rotate
   keys". Check: `https://<project-ref>.supabase.co/auth/v1/.well-known/jwks.json` must
   list at least one key.

## 3. The VM

1. Oracle console -> Compute -> Instances -> Create:
   - Image: Canonical Ubuntu 24.04 (aarch64).
   - Shape: Ampere `VM.Standard.A1.Flex`, **2 OCPUs, 12 GB memory** (the whole
     free allowance since Oracle halved it in 2026; older guides say 4 and 24). Check that the page says "Always Free-eligible".
   - Boot volume: 100–200 GB (200 GB in total is free).
   - Add your SSH public key.
   - "Out of capacity" is common: retry later or another availability domain.
2. Networking -> the instance's subnet -> security list: add ingress rules for TCP 80
   and TCP 443 from `0.0.0.0/0` (22 is already there).
3. Point the DuckDNS subdomain at the instance's public IP.
4. SSH in (`ssh ubuntu@<ip>`), then:

   ```sh
   sudo apt update && sudo apt upgrade -y
   # Ubuntu on Oracle blocks ports with iptables; open 80 and 443.
   sudo iptables -I INPUT 6 -m state --state NEW -p tcp --dport 80 -j ACCEPT
   sudo iptables -I INPUT 6 -m state --state NEW -p tcp --dport 443 -j ACCEPT
   sudo apt install -y iptables-persistent && sudo netfilter-persistent save
   # Docker
   curl -fsSL https://get.docker.com | sudo sh
   sudo usermod -aG docker ubuntu && exit   # log in again afterwards
   ```

5. Get the code and the settings:

   ```sh
   git clone https://github.com/<your-account>/lecture-assistant.git   # your fork
   cd lecture-assistant/infra/production
   cp production.env.example .env
   nano .env        # fill in every "replace-..." value (Supabase, DuckDNS, Vercel URL)
   chmod 600 .env
   ```

   The Vercel URL is not known yet: put the project name you will use
   (`https://<name>.vercel.app`) and fix it after step 4 if it differs.

6. Build and start (the first build takes a while):

   ```sh
   docker compose up -d --build valkey ollama
   docker compose run --rm migrate          # creates the tables in Supabase
   docker compose run --rm pull-model       # downloads the Ollama model(s)
   docker compose up -d                     # api, ingest, worker, caddy
   docker compose ps
   curl https://<SITE_DOMAIN>/readyz        # {"status":"ready","service":"api"}
   ```

   Whisper downloads its models on first use into the `model-cache` volume.

7. Create the first admin (needs `SEED_ADMIN_PASSWORD` to set a password directly,
   otherwise an invitation email is sent):

   ```sh
   docker compose run --rm -e SEED_ADMIN_PASSWORD='<a strong password>' api \
     python scripts/seed_admin.py --email you@example.org
   ```

   Type the password yourself; do not save it in shell history files or the repo
   (prefix the command with a space if `HISTCONTROL=ignorespace`).

8. Backups: install the nightly job from `infra/production/scripts/backup.sh` (see the
   comment at its top). Copy a dump off the server from time to time.

## 4. Vercel

1. Add New -> Project -> import the GitHub repository.
2. Root Directory: `apps/web`. Framework: Next.js (detected).
3. Environment variables (Production):
   - `NEXT_PUBLIC_API_BASE_URL` = `https://<SITE_DOMAIN>`
   - `INGEST_PUBLIC_URL` = `wss://<SITE_DOMAIN>`
   - `ENABLE_EXPERIMENTAL_COREPACK` = `1` (so Vercel uses the pnpm version pinned in
     the root `package.json`)
4. Deploy. If the URL differs from what you put in `CORS_ORIGINS` and `APP_BASE_URL`
   on the VM, fix the VM's `.env` and run `docker compose up -d` again.
5. Finish Supabase step 2.5 with this URL.

## 5. Keep-alive

GitHub repository -> Settings -> Secrets and variables -> Actions -> Variables -> New:
`KEEPALIVE_URL` = `https://<SITE_DOMAIN>/readyz`. The `Keep-alive` workflow then calls
it daily so the free Supabase project never pauses. Run it once by hand (Actions ->
Keep-alive -> Run workflow) to check.

## 6. Check everything

1. Open the Vercel URL, sign in as the admin, invite a teacher, create a course.
2. As the teacher: create a lecture, upload a PDF of slides and a short recording
   (Upload a recording). Wait: on CPU the transcript can take about as long as the
   recording, and notes longer.
3. Record a minute live from a phone; check live captions.
4. Publish; sign up as a student, join with the course code, read the transcript and
   notes, download the slides.
5. `docker compose logs -f worker` shows the jobs; nothing should log transcript text.

## Updating

```sh
cd ~/lecture-assistant && git pull
cd infra/production
docker compose build && docker compose run --rm migrate && docker compose up -d
```

Vercel redeploys the web app on every push to `main` by itself.

## Limits to know

- Speed: Whisper and the language model run on 2 ARM cores. Live captions may lag; if
  they cannot keep up, use a smaller `WHISPER_MODEL` (`tiny`) or rely on uploads and
  the final transcript. `JOBS_YIELD_TO_LIVE=true` pauses background jobs during live
  lectures.
- Supabase free: 500 MB database, 50,000 monthly active users, pauses after 7 days
  without activity (the keep-alive prevents it), no backups (the script does them).
- Supabase's free session pooler accepts 15 database clients in total. Keep
  3 x (`DB_POOL_SIZE` + `DB_MAX_OVERFLOW`) below 15.
- Oracle may reclaim a free VM that stays idle for 7 days (CPU, network and memory all
  under 20%). The keep-alive does not prevent it. Copy backups off the server,
  especially before holidays.
- Audio is about 115 MB per recorded hour; the retention job deletes it 90 days after
  publication. Watch the disk: `df -h`.
- Vercel Hobby is for non-commercial use.
