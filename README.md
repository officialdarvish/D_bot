<p align="center"><img src="docs/images/logo.png" alt="D BOT" width="130" /></p>
<h1 align="center">D BOT</h1>
<p align="center"><b>Your VPN shop. Your customers. One connected platform.</b></p>
<p align="center"><a href="README.md">🇬🇧 English</a> · <a href="README_FA.md">🇮🇷 فارسی</a></p>

**Branding and attribution.** D BOT is distributed under the [custom source license](LICENSE). Preserve its name, logos, and attribution. Rebranding and white-labeling require prior written permission from the project owner. See the [repository instructions for coding agents](AGENTS.md) and the [design copyright notice](DESIGN_COPYRIGHT.md).

<p align="center">
  <img src="https://img.shields.io/badge/version-1.4.0-7c3aed?style=flat-square" alt="Version 1.4.0" />
  <img src="https://img.shields.io/badge/Mini_App-Telegram-26A5E4?style=flat-square&logo=telegram&logoColor=white" alt="Telegram Mini App" />
  <img src="https://img.shields.io/badge/Database-PostgreSQL_16-4169E1?style=flat-square&logo=postgresql&logoColor=white" alt="PostgreSQL 16" />
  <img src="https://img.shields.io/badge/Deploy-Docker-2496ED?style=flat-square&logo=docker&logoColor=white" alt="Docker deployment" />
</p>

<p align="center"><img src="docs/images/readme-hero-rebecca.png" alt="D BOT — Telegram VPN sales and reseller automation with Sanaei, PasarGuard, MikroTik, NX Panel and Rebecca" width="100%" /></p>

<p align="center">
  <a href="#features">Explore features</a> ·
  <a href="#install">Quick install</a>
</p>

**From the first purchase to the next renewal, keep your VPN business in one connected workspace.** D BOT brings your Telegram shop, customer Mini App and reseller operations together with a dedicated web admin panel.

<table>
  <tr>
    <td width="33%" align="center" valign="top"><h3>🤖<br>Telegram Bot</h3><p>Sell subscriptions, deliver configurations and stay in touch with customers.</p></td>
    <td width="33%" align="center" valign="top"><h3>📱<br>Modern Mini App</h3><p>Buy, pay, request trials, track orders and manage services inside Telegram.</p></td>
    <td width="33%" align="center" valign="top"><h3>🖥️<br>Web Admin</h3><p>Manage servers, plans, users, payments and reports in EN / FA.</p></td>
  </tr>
</table>

<a id="features"></a>

## ✨ Built for your daily workflow

| Feature | What you get |
| --- | --- |
| 💱 Flexible pricing | Local prices in Toman or USD with automatic conversion through the configured exchange-rate system. |
| 💳 Payments & wallet | Card-to-card receipts, approval, wallet payments and top-ups; optional NOWPayments. |
| 🎫 Customer care | Tickets and replies, direct support, rules and per-app guides with tutorial videos. |
| 🏷️ Discounts | Fixed or percentage codes, usage limits and plan/server restrictions. |
| 🔔 Notifications | Payment and purchase updates, expiry/traffic alerts and administrator notifications. |
| 🎨 Make it yours | Edit bot buttons and messages; customize Mini App appearance and shortcuts. |
| 🔌 Telegram connectivity | Direct, HTTP/SOCKS, MikroTik SOCKS or V2/Xray routes, including Iranian VPS deployments. |
| 📊 Financial insight | Sales/order reports, reseller billing history and scheduled sales PDFs. |
| 🧰 Backups your way | Manual/scheduled database backups, full project archives and restore on another installation. |


### 🤝 Three ways to grow your reseller network

<table>
  <tr>
    <td width="33%" align="center" valign="top"><h3>📦<br>Volume</h3><p>Prepaid traffic packages and controlled sellable capacity.</p></td>
    <td width="33%" align="center" valign="top"><h3>⚡<br>Pay As You Go</h3><p>Usage-based billing with wallet and consumption tracking.</p></td>
    <td width="33%" align="center" valign="top"><h3>🌐<br>PasarGuard Panels</h3><p>Sell dedicated reseller web panels with scoped access.</p></td>
  </tr>
</table>

### 🔗 Connect the panels you use

| Sanaei / 3x-ui / X-UI | PasarGuard | MikroTik / OpenVPN | NX Panel |
| :---: | :---: | :---: | :---: |
| Xray services | Public & reseller services | Router & OpenVPN services | Public & D BOT reseller services |

Multi-server support with inbound/group policies. Available operations follow provider permissions.

NX Panel uses an API token and templates for public subscriptions and D BOT volume/PAYG resellers. Supported operations include account creation, renewal, traffic/day increases, enable/disable, deletion, usage and HWID management. OpenVPN, OpenConnect and WireGuard files are available when returned by NX; NX administrator-account sales are not supported. See the [NX Panel setup guide](docs/NX_PANEL_FA.md).

<a id="install"></a>

## 🚀 From setup to your first sale

On a fresh Linux VPS, point your domain at the server and run:

```bash
bash <(curl -Ls https://raw.githubusercontent.com/officialdarvish/D_bot/main/install.sh)
```

1. **Install:** configure domain/SSL, Telegram credentials, web login and PostgreSQL.
2. **Complete Setup Wizard:** choose channel/rule options, bot/support details, home message and private web path; click **Save and complete setup**.
3. **Start selling:** connect your panels, add plans and enable the Mini App from the web admin.

<details>
<summary><b>⌨️ Setup & quick commands</b></summary>

Run `dbot` or `dbot menu` to open the Control Center. Enter the menu number or use its direct command:

| Menu | Command | Action |
| --- | --- | --- |
| 1 / 2 | `dbot status` / `dbot logs` | Container status / live logs (`Ctrl+C` to exit logs) |
| 3 / 4 / 5 | `dbot restart` / `dbot start` / `dbot stop` | Manage services |
| 6 | `dbot update` | Update and rebuild |
| 7 | `dbot backup` | Full project backup using the saved protection mode |
| 8 / 9 | — | View / edit setup values |
| 10 / 11 | — / `dbot credentials` | Nginx/SSL / Credentials Center |
| 13 | `dbot backups` | Manage saved backups |
| 0 | — | Exit menu |

Use `dbot backup-keys` to export the registered private recovery keys. Save sensitive output in a safe location with `umask 077`.

</details>

## 🔐 Choose how your backups are protected

Choose the mode in **Backup & Restore** or **Settings**, then save before creating backups:

| Mode | Recovery on a new VPS |
| --- | --- |
| Normal | No whole-file encryption; the database JSON or project archive is readable. |
| Private key | Use the recovery key or `dbot-recovery-keys.json`. Saving sends all registered backup keys to the configured destination; each delivered private-key backup also sends a separate key-list message. |
| AES password | AES-256-GCM with scrypt; use the password set when the backup was created. The password is not sent with the backup. |

Keep an offline copy of keys/passwords. Anyone with both a private-key backup and its recovery keys can restore it. Changing protection affects new files only. Database `.dbot`/JSON backups restore through web or bot; full project archives use the archive recovery tool. [Backup guide](docs/ENCRYPTED_BACKUPS_FA.md).

<details>
<summary><b>🐳 One Docker stack, connected services</b></summary>

Python / Aiogram / FastAPI + Next.js, with **PostgreSQL 16** for persistent data and **Redis** for runtime state/cache. The web admin and Mini App share the same backend.

<p align="center"><img src="docs/images/stack-diagram.svg" alt="D BOT Docker service architecture" width="100%" /></p>

</details>

NX Panel connections preserve the private web path whether entered separately or included in the panel URL, and normalize pasted API/login suffixes. Test/add/edit share the same URL handling. For template 404 errors, verify the panel origin, port, private path and API v1 support; see the [NX guide](docs/NX_PANEL_FA.md).

## WIzard Setup D Bot

The first-run wizard is named **WIzard Setup D Bot**. Its screens reuse the exported web-panel styles, with responsive forms, matching controls, an accessible progress indicator and Persian/English layout support. Embedded settings retain their normal web-panel appearance.

Wizard server saves use JSON responses, including legacy XMLHttpRequest clients. Expired sessions and non-JSON proxy pages produce a readable error without automatically repeating a server save; check the server list before retrying an ambiguous result.

Initial setup hides the server tags and shows “Your server has been added successfully.” after a confirmed save, translated to Persian when selected.

All wizard stages use the panel’s shared styles, compact form controls and matching surfaces. A responsive step list tracks the current stage and allows returning to previous stages. Embedded forms show a loading state; saving disables repeated clicks, and unsaved embedded changes must be saved before moving on. Persian/English directions and frame titles follow the selected language.

The general **Settings** page is excluded from initial setup and remains available in the main admin panel. Embedded configuration stages are optional: use **Continue** to keep existing values; save any edits before continuing.

Disabled optional modules only block their own matching Telegram actions. `/start` (including referral links) and the restart button reach the main navigation even if a previous module form is still active. The existing administrator bot on/off switch and normal access checks remain independent.

Custom Telegram purchases ask for **volume (GB) first**, then **number of days**, for both public plans and reseller packages. Each answer is checked against the configured limits. A purchase snapshot and final price are created only after both answers are valid; the Back button on the days step returns to volume selection.

In **Servers → Add/Edit NX → NX subscription formats**, select V2Ray/Base64, Clash/mihomo YAML, sing-box JSON, Xray JSON and/or plain share links. The same choice is available during setup. Delivery derives explicit `?format=` URLs from NX API `subUrl`, preserving its public/wildcard host and private path, then generates a separate matching QR for every selected format. Legacy connections default to V2Ray/Base64; the first selected format is used for the primary stored link and Mini App copy/QR. NX templates still determine the underlying VPN protocols; NX omits protocols a format cannot represent. API create responses are reused and QR generation does not download subscriptions or register client devices. See [NX configuration](docs/NX_PANEL_FA.md).

## Backup settings reliability

Backup-channel detection and shared settings writes now use atomic database upserts, so simultaneous Telegram updates cannot insert duplicate setting keys. Committed writes also refresh the settings cache. No database reset or manual configuration is required.

## Discount code scope

In **Discount Codes**, select multiple allowed categories and plans when adding or editing a code. Empty scopes allow all; nonempty server, category and plan restrictions must all match. Restrictions are checked again at checkout in the Telegram bot and Mini App, including renewals. Existing codes retain their previous behavior until restricted.

## Active D BOT installations

**Anonymous installation reporting is enabled by default after installation/update.** Every five minutes D BOT sends only a stable, random 256-bit installation token over HTTPS to `https://count.botgiftshop.ir/heartbeat`. The service stores its SHA-256 hash and last-seen time to display the aggregate of installations active within 15 minutes; this is not a count of people, customers or VPN connections. HTTPS protects the request in transit; the destination is public and is not hidden from server owners. No Telegram IDs, bot tokens, domain, customer count or version are sent. As with any network request, the server sees a source IP in transit; the supplied service does not persist it in request logs or the database.

Standard installations with no previous counter settings connect automatically on their next update/restart. A blank legacy URL uses the central default. **An explicit `DBOT_COUNTER_ENABLED=false` is preserved**, including old installations with that value; it must be changed to `true` if their owner wants to participate. Custom HTTPS endpoints remain supported. There is no web-panel toggle. To opt out on your VPS, set `DBOT_COUNTER_ENABLED=false` in `.env` and recreate API/bot containers. Failures do not interrupt bot operation; disconnected installations expire after 15 minutes. [Counter deployment, settings and limitations](integrations/installation_counter/README.md).

## Project Maintainer

[@officialdarvish](https://github.com/officialdarvish)

## PostgreSQL password recovery

If API startup reports `InvalidPasswordError`, install the latest source with `sudo dbot update`, then run `sudo dbot repair-db-auth`. The repair uses the current Compose password for bundled PostgreSQL, verifies access to the existing database, and recreates the API and bot containers. If this happened during initial setup, open `sudo dbot` and select **Apply Nginx/SSL** once the API is healthy.

New PostgreSQL passwords in the installer and the VPS menu use 12–128 English letters, digits, underscores or hyphens. The installer can generate one automatically.

## Rebecca (Build 32)

The Rebecca integration is included in Build 32. Add Rebecca from **Servers** or **Wizard Setup** using a personal `rk_…` key. Assign one Rebecca Service to a plan, trial or reseller connection. D BOT uses Rebecca's public subscription URL and offers explicit client-format links with QR codes in Telegram and the Mini App. The Mini App can display individual configs and profile downloads published by Rebecca. [Setup and subscription formats](docs/REBECCA_PANEL_FA.md).
