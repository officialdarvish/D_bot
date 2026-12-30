<picture>
  <img src="docs/images/readme-hero-rebecca.png" alt="D BOT with Sanaei, PasarGuard, MikroTik, NX Panel and Rebecca" width="100%" />
</picture>

<p align="center"><strong>VPN subscriptions, payments and reseller management on Telegram.</strong><br><a href="README_FA.md">فارسی</a></p>

<p align="center"><a href="LICENSE"><img src="https://img.shields.io/badge/License-Proprietary-red" alt="License: Proprietary" /></a></p>

<a id="features"></a>

## ✨ Features

- 🤖 **Telegram Bot & Mini App** · A storefront and customer dashboard inside Telegram.
- 🖥️ **Web Admin** · Manage servers, plans and users in English or Persian.
- 🎟️ **Subscriptions & trials** · Sell, renew and issue trial accounts with subscription links and QR codes.
- 💳 **Payments & discounts** · Wallet, card-to-card transfers and discount codes.
- 🤝 **Resellers** · Prepaid traffic packages and pay-as-you-go (PAYG) billing.
- 🎨 **Customization** · Edit bot and Mini App texts and buttons.
- 🛠️ **D Bot Center** · Run `sudo dbot` on your VPS to manage services, check logs, update, back up and configure Nginx/SSL.
- 🔐 **Backups** · Create encrypted backups and restore them from Web Admin.

🔌 **Supported panels** · Sanaei / 3x-ui · PasarGuard · MikroTik / OpenVPN · NX Panel · Rebecca

<a id="install"></a>

## 🚀 Quick install

Point your domain to a Linux VPS, then run as root:

```bash
bash <(curl -fsSL https://raw.githubusercontent.com/officialdarvish/D_bot/main/install.sh)
```

For ZIP installation, download the [latest release](https://github.com/officialdarvish/D_bot/releases/latest) and run `sudo bash install.sh` from the extracted project. Open **Wizard Setup**, connect a panel and add your first plan.

For direct source launches without Docker, [build and verify the frontend export](docs/FRONTEND_RELEASE.md) first. Official release ZIPs include a verified fresh export.

📚 [Setup & updates](docs/WEB_SETUP_UPDATE_STATUS_FA.md) · [NX Panel](docs/NX_PANEL_FA.md) · [Rebecca](docs/REBECCA_PANEL_FA.md) · [Licence & receipt app](docs/LICENCE-FA.md)

## 💬 Telegram

👤 **Maintainer** [@itsme_Darvish](https://t.me/itsme_Darvish) · 📣 **Channel** [@officialdarvishchannel](https://t.me/officialdarvishchannel) · 👥 **Group** [@official_darvish](https://t.me/official_darvish)

---

Anonymous install counting is enabled by default and uses a random install ID. [Data and settings](integrations/installation_counter/README.md)

## License

D BOT is proprietary, source-available software; public access is not an open-source grant. Personal and commercial operation require a valid authorization. Redistribution, resale of the software, rebranding and circumvention of licensing controls are prohibited except as expressly authorized or required by law. Third-party rights and previously granted rights remain intact. See the [authoritative English license](LICENSE) and [Persian translation](LICENSE.fa.md).

Maintained by [@officialdarvish](https://github.com/officialdarvish). D BOT’s name, logo and attribution must be preserved. [Source license](LICENSE) · [Design notice](DESIGN_COPYRIGHT.md)
