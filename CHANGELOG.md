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
- Start scripts, public link for phones, optional graphics card support
