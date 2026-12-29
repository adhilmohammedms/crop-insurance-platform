# Progress

Where the project stands, so that anyone (or a new session) can continue. The full brief is in [docs/SPEC.md](docs/SPEC.md).

| Step | What | State |
|---|---|---|
| 1 | Check the old project, copy what is useful | done |
| 2 | Architecture, database, design system, set-up, repo, demo data | done |
| 3 | Login and home pages | done |
| 4 | Claim form, uploads, flood model, results | done |
| 5 | Smart contracts, recording claims | done, tested on the real chain |
| 6 | Approval, payment, rejection | done |
| 7 | Status page, sending again, notifications | done |
| 8 | Verify button, phone tests through the tunnel | Verify done, phone test through the tunnel open |
| 9 | Full testing, separate review, polish, README | browser tests and layout checks done; separate review and README open |
| 10 | Go online on AWS | not started, needs the owner's OK |

## Notes for whoever continues

- `docker compose up -d --build` starts everything. `docker compose exec api python -m app.cli demo-logins` shows the demo accounts.
- `node e2e/stack.mjs up` starts a second, separate installation for the browser tests (port 8090, own database, stand-in model). Stop the
  normal one first on a computer with 16 GB RAM or less: `docker compose stop`.
- The model weights are private, see [models/README.md](models/README.md).
- Reasons behind choices are in [docs/DECISIONS.md](docs/DECISIONS.md).
