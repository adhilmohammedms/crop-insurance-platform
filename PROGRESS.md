# Progress

Where the project stands, so that anyone (or a new session) can continue. The full brief is in [docs/SPEC.md](docs/SPEC.md).

| Step | What | State |
|---|---|---|
| 1 | Check the old project, copy what is useful | done |
| 2 | Architecture, database, design system, set-up, repo, demo data | back end done, design system next |
| 3 | Login and home pages | API done, pages next |
| 4 | Claim form, uploads, flood model, results | API done, pages next |
| 5 | Smart contracts, recording claims | done, tested on the real chain |
| 6 | Approval, payment, rejection | API done, pages next |
| 7 | Status page, sending again, notifications | API done, pages next |
| 8 | Verify button, phone tests through the tunnel | API done, pages next |
| 9 | Full testing, separate review, polish, README | open |
| 10 | Go online on AWS | not started, needs the owner's OK |

## Notes for whoever continues

- `docker compose up -d --build` starts everything. `docker compose exec api python -m app.cli demo-logins` shows the demo accounts.
- The model weights are private, see [models/README.md](models/README.md).
- Reasons behind choices are in [docs/DECISIONS.md](docs/DECISIONS.md).
