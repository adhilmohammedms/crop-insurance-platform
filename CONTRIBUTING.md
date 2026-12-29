# Working on this project together

1. Clone the repo and switch on the safety check once. It stops passwords, phone numbers, model weights and similar from being committed:

   ```
   git config core.hooksPath .githooks
   ```

2. Before you start: `git pull --rebase`. Commit small steps with a clear message, then `git pull --rebase` again and `git push`.
3. Never use `git push --force`. If two people changed the same lines, talk to each other and keep both changes.
4. The tests run on GitHub after every push. If they turn red, fix that first.

**Never commit:** `.env` files, passwords, keys, real names, phone numbers, bank details, personal photos, dataset images or model weights.
Use fictional people and the 555 phone numbers in tests.

## Adding a team member

The owner opens the repo on GitHub → *Settings* → *Collaborators* → *Add people*, or runs:

```
gh api -X PUT repos/OWNER/crop-insurance-platform/collaborators/USERNAME -f permission=push
```

## Running the tests

| What | Command |
|---|---|
| Contracts | `cd blockchain && npm install && npm test` |
| Contracts changed? Update the build | `cd blockchain && npm run build` |
| API | `cd blockchain && npm install`, then `cd backend && pip install -r requirements-dev.txt && python -m pytest` (needs PostgreSQL, see `backend/tests/conftest.py`; the tests start their own small blockchain from `blockchain/`) |
| Flood engine | `cd model-service && python -m pytest` |
| App | `cd frontend && npm install && npm test && npm run build` |
| Everything in a real browser | `docker compose stop`, then `cd e2e && npm install && npx playwright install chromium webkit && node stack.mjs up && npx playwright test` |

WebKit is the engine of Safari on the iPhone. The browser tests use a second installation with its own data on port 8090, so your demo data stays as it is. `node stack.mjs stop` stops it.
For changes to the app, `cd frontend && npm run dev` shows them at once and uses the API of the running platform.

Text style: simple words, short sentences. Colours, spacing and buttons come from the shared design system, please do not add one-off styles.
