# CropShield: smart contract crop insurance

[![tests](https://github.com/adhilmohammedms/crop-insurance-platform/actions/workflows/tests.yml/badge.svg)](https://github.com/adhilmohammedms/crop-insurance-platform/actions/workflows/tests.yml)

Final-year project: **Autonomous Smart Contract-Based Crop Insurance Platform**.

A farmer reports crop damage from a phone. For floods, a model marks the flooded part on an aerial image. An insurance officer looks at the
evidence and decides. A smart contract pays the approved amount and records every step on a private blockchain, so nobody can change a
claim later without being noticed.

> **This is a demo.** Fictional people, test rupees, no real bank. The flood model is experimental and only assists the officer.

![Farmer app: home, flood map, payment](docs/images/farmer-app.jpg)

![Officer portal: evidence and decision side by side](docs/images/officer-portal.jpg)

*The photos in the demo are drawn by the computer.*

## Start it

You need [Docker Desktop](https://www.docker.com/products/docker-desktop/) (running), about 8 GB RAM and 10 GB of free disk space.

```
git clone https://github.com/adhilmohammedms/crop-insurance-platform.git
cd crop-insurance-platform
docker compose up -d --build
```

The first start takes some minutes. It creates its own passwords and keys, the database, the blockchain and the demo data.

| | |
|---|---|
| Home page with a button for each portal | http://localhost:8080 |
| Farmer portal | http://localhost:8080/login |
| Officer portal | http://localhost:8080/officer/ |
| Show the demo logins | `docker compose exec api python -m app.cli demo-logins` |

Every installation has its own random passwords, so they are not written here. New farmers can also register in the app.
Please use made-up details, for example a phone number that starts with 555.

**Flood model:** the trained files may not be shared, so they are not in this repo. Without them everything works except the flood check, and
flood claims say "Needs manual assessment". Team members put the two files into `models/`, others can create a stand-in:
[models/README.md](models/README.md).

## Open it on a phone

```
powershell -ExecutionPolicy Bypass -File scripts/tunnel.ps1      Windows
sh scripts/tunnel.sh                                             macOS, Linux
```

This shows a public HTTPS link and a QR code. Scan it, log in, and choose *Add to Home screen* in the browser menu to install the app. Then switch
on notifications under *Account*. (iPhone: install it first, notifications only work in the installed app.)

The link works while this computer is on. Close it with `-Stop` or `--stop`.

**The link is new after every start.** For the phone that is a different website: an app installed from the old link no longer opens, and a claim
that was not sent yet stays under the old address. So send open claims before you stop the link, and install the app again from the new one.

## Put it on a server

For a link that stays the same and works while your own computer is off. You need an Ubuntu 24.04 server with 2 processors and 4 GB of memory, a public
name that points to it, and the open ports 80 and 443.

```
git clone https://github.com/adhilmohammedms/crop-insurance-platform && cd crop-insurance-platform
sudo sh scripts/server.sh crop.example.com
```

Copy the two flood model files into `models/` first (privately, never through this repo), or add `--without-model`. The script installs Docker, builds
and starts everything, and gets a free HTTPS certificate. To update: `git pull`, then run the script again. The data stays.

**Without a server and without a card:** a free GitHub Codespace (2 processors, 8 GB) can run the platform for a demonstration. Create one, name it
*CropShield demo server*, copy the model files into `models/`, then `powershell -ExecutionPolicy Bypass -File scripts/cloud.ps1` starts it and shows a
public link, `-Stop` stops it. It stops by itself after some hours without activity. The link is the
same after every start; GitHub shows each visitor a warning page once. A reserve link without that page is new every time.

## A five-minute tour

1. **Farmer:** log in as the first demo farmer, *Report damage*, choose a field and *Flood*, add photos and send. Or open a claim that is already there.
2. **Officer:** open *Claims*, choose the new claim, look at the evidence. *Approve*, type an amount, check it and pay. Or reject it with a reason.
3. **Farmer:** the claim changes by itself. An approved claim shows the amount, date and transaction number. A rejected one shows the reason and can be corrected and sent again.
4. **Show that cheating is noticed.** Change an amount directly in the database:

   ```
   docker compose exec db psql -U crop -c "update decisions set amount = 9900000 where claim_id = (select id from claims where number = 1)"
   ```

   Open the approved claim that ends with `000001` as the officer and press *Verify*: "This record was changed!", with both values. (Amounts are stored in paise.) Put it back:

   ```
   docker compose exec db psql -U crop -c "update decisions set amount = 6250000 where claim_id = (select id from claims where number = 1)"
   ```

5. **Show that nothing is lost.** Switch the blockchain off with `docker compose stop chain`, send a claim, and it says "Waiting to be recorded".
   `docker compose start chain`, and it is recorded.

## How it works

```mermaid
flowchart LR
  F[Farmer app<br/>phone, works offline] --> W[Web server]
  O[Officer portal] --> W
  W --> A[API<br/>FastAPI]
  A --> D[(PostgreSQL<br/>personal data)]
  A --> P[(Files<br/>photos, maps)]
  D --> K[Worker]
  K --> M[Flood model]
  K --> C[Private blockchain<br/>Besu + 4 contracts]
```

- The API saves a claim or decision together with a *job*. The worker writes the job to the blockchain and waits for the confirmation.
  Only then the claim is shown as recorded, approved or rejected. If anything is down, the job waits and is tried again, and it can never pay twice.
- **On the blockchain:** IDs, crop, cause, dates, damage %, amount, transaction number, type of rejection, and hashes of the photos, the account number and the
  full rejection reason. **Only in the database:** names, phone numbers, account numbers, photos, full texts.
- The contract itself refuses a second decision, an amount above the remaining cover, and a payment the insurer cannot afford.

| Folder | What |
|---|---|
| `frontend/` | both portals, React and TypeScript |
| `backend/` | API, worker, admin commands, Python |
| `blockchain/` | contracts in Solidity, with tests |
| `model-service/` | flood model server |
| `e2e/` | browser tests and page pictures |
| `gateway/`, `scripts/` | web server settings, start and phone link scripts |
| `docs/` | [brief](docs/SPEC.md), [decisions and reasons](docs/DECISIONS.md), [test report](docs/TEST_REPORT.md) |

## Useful commands

| | |
|---|---|
| Stop, keep all data | `docker compose stop` |
| Start again | `docker compose up -d` |
| What is running | `docker compose ps` |
| Messages of one part | `docker compose logs --tail 50 worker` |
| New officer | `docker compose exec api python -m app.cli create-officer OFF-002 "Full Name"` |
| New password | `docker compose exec api python -m app.cli reset-password farmer 5550001001` |
| More test money for the insurer | `docker compose exec worker python -m app.cli top-up 1000000` |

`docker compose down -v` deletes **all** data, including the blockchain.

### Backup and repair

The database, the blockchain and the pictures belong together. Stop everything, then copy *all* volumes (`docker volume ls`, they start with
`crop-insurance_`) and restore them together. If only one of them is replaced, the platform notices it, stops recording and paying, and says so to the officers.

After a power cut the blockchain can miss the records of the last seconds, while the database still has them. The officers then see "The blockchain lost its
newest records". This writes them again as they are in the database, in the same order, and nothing is paid twice:

```
docker compose exec worker python -m app.cli repair-chain
```

Settings can be put into a file called `.env`, see [.env.example](.env.example). With an NVIDIA graphics card, `scripts/start.ps1 -Gpu` or
`scripts/start.sh --gpu` makes the flood check faster.

## If something does not work

| Problem | Try |
|---|---|
| "port is already allocated" | Put `PORT=8090` into `.env`, start again, open http://localhost:8090 |
| The page says the server is starting | Wait a minute, then look at `docker compose ps` |
| "Flood model is not installed" | Add the model files (see above), then `docker compose restart model` |
| Very slow, or parts restart | Give Docker at least 6 GB: *Docker Desktop, Settings, Resources* |
| The phone link does not open | Wait a minute, or run the script again for a new link |
| "Blockchain stopped: wrong data" | Open the officer portal to see why. Either repair it, or restore the volumes that belong together, see [Backup and repair](#backup-and-repair) |

## What it cannot do

- The flood model learned from fields in the **USA**. It has not been checked on Indian crops, and paddy normally stands in water, which it can take for a flood.
- It only measures **flood**. Drought, pests, fire, storm and other damage always go to manual assessment.
- It needs an **aerial** image at about 10 cm per pixel. Phone photos are evidence for the officer, no percentage is calculated from them.
- *Verify* compares the claim, its pictures, the policy, the decision and the payment. Names and phone numbers are never written on the blockchain, so changes to them are not noticed.
- The blockchain is private and has one node. It shows changes in the database, but whoever controls the server and all its keys could start a new chain.
- An unsent claim is sent while the app is open. Phones do not let a website send in the background after it was closed.
- The bank is simulated.

## Working on it

See [CONTRIBUTING.md](CONTRIBUTING.md), [PROGRESS.md](PROGRESS.md) and [CHANGELOG.md](CHANGELOG.md).

Flood model data: M. T. Chiu et al., *Agriculture-Vision: A Large Aerial Image Database for Agricultural Pattern Analysis*, CVPR 2020.
