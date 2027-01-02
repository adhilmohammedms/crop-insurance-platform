# Changelog

## Unreleased

- Smart contracts for policies, claims, decisions and test-rupee payments, with tests
- Web API for farmers and officers, background worker, database
- Flood model service with progress, quality notes and a wrong-image-type warning
- Docker Compose set-up that creates its own passwords and keys, demo people and claims
- Farmer app (installable, works offline, unsent claims are kept) and officer portal, one shared design
- Browser tests at phone and desktop size, layout and accessibility checks of every page at five sizes, outage tests
- After two separate reviews:
  - *Verify* covers the policy, the payment, all dates and every picture, and cannot be avoided by editing the database
  - A replaced blockchain or an old database is noticed, and recording and paying stop
  - The part that is open to the internet no longer has the keys that can pay or sign
  - Pictures of an unsent claim stay on the phone, drafts are safe on shared phones and in several windows, the app opens without internet right after the first login
  - 60 megapixel images fit into the memory of the containers
  - The officer can enter the ground resolution, record a refused claim again and save the flood map
- After a third review, of these changes:
  - A chain that lost its newest records (power cut) is noticed, and `repair-chain` writes them again without paying twice
  - *Record again* works when new evidence is waiting too
  - The API has no blockchain secret any more, also not the one of the farmers' test-rupee accounts
  - *Verify* gives no false alarm while the worker finishes something
  - The app says why the server does not take a picture, and marks old information until everything was loaded again
- Home page with two buttons, one to the farmer app and one to the officer portal
- The flood share is shown as an estimated range, for example 40–45%, instead of an exact number
- `scripts/cloud.ps1` starts and stops a demo server in GitHub Codespaces, with a link that stays the same
- The link scripts no longer show an old link after a restart
- `scripts/server.sh` puts the platform on a public Ubuntu server with its own HTTPS address
- Start scripts, public link for phones, optional graphics card support
