# B-01: AWS server, hostname and HTTPS

**Owner:** Role B (name: Anurag)  **Size:** M  **Needs:** S-01  **Due:** 17:00 IST
**Status:** To do

## Goal
One EC2 server in Mumbai with Docker, a fixed IP, a hostname and a working HTTPS certificate,
inside a $50 budget alert. Every other task deploys onto this server, and judges open its link.

## Keys and accounts needed
- AWS console login (the team's new account, Free plan, $100 credit).
- EC2 key pair: **EC2 → Key pairs → Create key pair** (ED25519, `.pem`). Keep it outside the
  repo (`chmod 400 anshin.pem`); share it with the team privately.
- `DUCKDNS_TOKEN` (optional): duckdns.org → sign in → the token is at the top of the page.

## Files you may edit
- New: `infra/caddy/Caddyfile` (a first version that only proves HTTPS; B-02 adds the routes).
- New: `infra/AWS.md` (start it here; B-02 finishes it).
- This task file.

## Files you must not touch
- Application code. Nothing in this task goes into git except the two files above. Never put
  the IP's private details, the `.pem` or a token in git.

## Steps
1. Sign in. Set the region (top right) to **Asia Pacific (Mumbai) ap-south-1**. Check the
   account plan is **Free** (Billing → home). Do not click "Upgrade plan" without the team.
2. **Budget alert**: Billing and Cost Management → **Budgets → Create budget** → "Use a template"
   → **Monthly cost budget** → amount **$50** → your e-mail. If Budgets is not available on the
   Free plan (not confirmed in the docs), write that in Notes and rely on the Free plan's credit
   e-mails and the Cost and Usage widget.
3. **Security group** `anshin-sg` (EC2 → Security Groups → Create), inbound:
   - TCP 22 from **My IP** only;
   - TCP 80 and TCP 443 from `0.0.0.0/0` and `::/0`;
   - UDP **32768–60999** from `0.0.0.0/0` (the call bridge's WebRTC; A-03 may narrow it).
   Outbound: all (default).
4. **Launch the instance** (EC2 → Launch instance): name `anshin-prod`, **Ubuntu Server 24.04 LTS
   (x86_64)**, type **t3a.large**, your key pair, `anshin-sg`, storage **30 GiB gp3**.
   If AWS refuses t3a.large on the Free plan ("not eligible for Free Tier" or similar), choose
   **m7i-flex.large** (2 vCPU, 8 GiB, free-tier eligible) and write it in Notes.
5. **Elastic IP**: EC2 → Elastic IPs → **Allocate** → **Associate** with `anshin-prod`. (A public
   IPv4 address costs a small hourly amount from the credit; check the price page.)
6. **SSH**: `ssh -i anshin.pem ubuntu@<elastic-ip>`. Then on the server:
   - `sudo apt update && sudo apt -y upgrade`
   - Install **Docker Engine and the compose plugin** from Docker's apt repository, following
     docs.docker.com/engine/install/ubuntu exactly (not the `docker.io` package).
   - `sudo usermod -aG docker ubuntu`, log out and in, `docker run --rm hello-world`.
   - Add a 4 GB swap file (image builds can spike memory).
   - `git clone` the repo to `/opt/anshin` (public repo, read-only clone is enough).
7. **Hostname**: duckdns.org → sign in → add a subdomain (for example `anshin-codered`) → set
   **current ip** to the Elastic IP → **update ip**. Check: `dig +short <sub>.duckdns.org` prints
   the Elastic IP. Fallback with no account: `<elastic-ip>.sslip.io`.
8. **HTTPS check**: write `infra/caddy/Caddyfile` with only `{$PUBLIC_HOST} { respond "Anshin
   server OK" }`, and run Caddy once on the server
   (`docker run --rm -p 80:80 -p 443:443 -e PUBLIC_HOST=<host> -v $PWD/infra/caddy/Caddyfile:/etc/caddy/Caddyfile caddy:2`).
   Caddy gets a Let's Encrypt certificate by itself (ports 80 and 443 must be open). Stop it after
   the check; B-02 runs Caddy in compose.
9. Start `infra/AWS.md` with steps 1–8 as you really did them (instance type, region, SG rules,
   hostname), with placeholders instead of the IP and the token.

## Done when
- [ ] `https://<host>/` shows "Anshin server OK" with a valid certificate (padlock, no warning).
- [ ] `ssh -i anshin.pem ubuntu@<host>` works from your IP only; `docker compose version` works.
- [ ] The Elastic IP is attached; the hostname resolves to it.
- [ ] The $50 budget alert exists (or Notes says why not and what replaces it).
- [ ] `infra/AWS.md` has the steps; no secret is in git.

## Test
```bash
dig +short <host>
curl -sI https://<host>/ | head -1        # HTTP/2 200
ssh -i anshin.pem ubuntu@<host> 'docker compose version && free -h && df -h /'
```

## Notes
(Instance type used, Budgets result, hostname, anything that differs.)

## Hand-off
Tell the team the hostname (`https://<host>`). B-02 starts. Give the `.pem` privately to whoever
else may redeploy.
