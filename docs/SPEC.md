# Project specification

The original brief for this project, saved without folder paths and usernames.

Build our final-year project: "Autonomous Smart Contract-Based Crop Insurance Platform". It has a farmer portal, an insurance officer portal, a flood-damage segmentation model on the server, and a blockchain with smart contracts.

Docker Desktop, Git and the GitHub CLI are already installed on this Windows PC.

Quality matters more than speed. It must work reliably and look great on both mobile and desktop.

## 0. HOW TO WORK

Do steps 1 to 9 of section 12 in one go, without waiting for me. Make the best decisions yourself and write them in docs/DECISIONS.md. If something fails, fix it and continue. If you are truly stuck on one part, note it in PROGRESS.md and move on.

You may do these without asking:
- Read everything in the old project folder
- Create, edit and delete files in the project folder
- Install the free tools and packages this project needs
- Run servers, Docker, tests and the model
- Create the PUBLIC GitHub repo, invite the friends listed above, commit, and push to its main branch

Stop and ask me only for:
- Anything that costs money
- Changing or deleting anything outside the project folder. Copy what you need from the old folder.
- Force-pushing, deleting a repo, or touching my other GitHub repos
- Step 10 (going online)

Never put passwords, tokens or keys in the code, the chat or GitHub.

## 1. WHAT WE ALREADY BUILT

This is a summary from an earlier session. Check it quickly against the actual files, reuse what works, and start building.

A. Flood Scan (working)
- It takes an infrared field image from above, marks standing water, and gives the % of crop flooded.
- Model: UNet++ with EfficientNet-B3, trained on Agriculture-Vision aerial images (86,641 tiles). There is an infrared model and a matching colour model.
- Validation scores, infrared / colour:
  Pixels correct: 88.8% / 87.6%
  Flood IoU: 0.755 / 0.725
  Recall: 90.1% / 90.3%
  Precision: 82.3% / 78.6%
- The page has drag-and-drop upload (PNG, JPG, TIFF), optional ground resolution, flood %, flooded area, crop area analysed, a before/after slider, map download, a session scan list and a /research page.

B. Shared claims console (prototype)
- One console with no login. Anyone who opens it sees everything.
- Claims tab: choose a policy, upload a drone photo, outline the field, run the damage check, submit to the smart contract, withdraw the payout.
- Second tab: add farmers, fields and policies, and register policies on the blockchain.
- It also has evidence checks, contract activity, portfolio totals, manual-review warnings, and 55 passing tests.
- It pays only if damage reaches the policy trigger (20% by default).
- It still uses the original corn-damage model. Flood Scan is NOT connected to it.

C. What failed or is unfinished
- An early colour model for storm damage scored worse than the original, and later storm detection was unreliable (IoU 0.073). Do not use storm detection.
- The model cannot tell a pond from a flood, and cannot tell if someone uploaded the wrong type of image.
- It is labelled "experimental" because it narrowly missed our export check (0.00106 against a limit of 0.001). Keep that label and do not loosen the check.
- The final one-time test has not been run. Do not run it or use that data.
- Farmer and officer logins were never built.

## 2. REUSE

- Copy the useful parts into the new folder and run their existing tests there.
- Reuse the working backend, contracts, field outlining, evidence checks and Flood Scan features instead of rebuilding them.
- If the old tech stack is different, keep the parts that work and build the rest with the stack in section 7.

## 3. MODEL RULES

- Use the infrared flood model for infrared images from above, and the colour flood model for colour images from above.
- The user selects the image type. Warn them if the file does not seem to match.
- Phone photos are saved as evidence for the officer. Do not calculate a damage % from them.
- The model measures flood only. For drought, pest, fire, storm and other causes, show "Needs manual assessment" and never invent a number.
- Always show the "Experimental" label, and say the result only assists the officer.
- Do not claim it is accurate for Indian crops. It was trained on US fields, and paddy fields can normally hold water.
- Run it as a background job with a progress state. Measure its speed on CPU. If averaging over 8 views is too slow, reduce it and record how much accuracy is lost.

## 4. FARMER PORTAL

Mobile web application (PWA). It has an icon on the phone like an app but opens in the browser. Mostly used on mobile, and it must also work well on desktop.

Login
- Existing users log in. New users can register, add a plot and choose a policy.

Home page
- Farmer details, plots, and policies taken
- Coverage for each policy: what damage is covered and how much the farmer can get

Claim submission page
- Select the damaged field and policy, then enter the crop, cause, date and time of damage, and description.
- Upload phone photos of the damage, and a drone or aerial image if available.
- For flood claims with an aerial image, the server runs the model and shows the damage map, before/after slider and damage % on the phone.
- A claim can be submitted without an aerial image. The officer can add one later, and the farmer then sees that result too.
- Show a summary before submitting. On submit, record the claim on the blockchain.

Claim status page
- Every claim is a clickable box with its claim ID and status: Pending, Approved or Rejected.
- Approved: show that the amount was transferred. Clicking shows amount, date and time, and transaction number.
- Rejected: clicking shows the claim ID, submitted photos and the reason. The farmer can correct the form and submit again.
- Send a phone notification on approval or rejection.

## 5. INSURANCE OFFICER PORTAL

- Login only, no registration. The system admin creates officer accounts using a script.
- Home page: show the different policies. Clicking one shows all farmers who have taken it.
- Pending claims page: clicking a claim shows farmer, field, policy and coverage, crop, cause and date of damage, photos, segmentation image, damage %, evidence checks and warnings.
- The officer can add an aerial image to a claim and run the model on it.
- Show whether the damage reaches the policy trigger as guidance. The officer makes the final decision.
- Approve: type the amount, for example ₹50,000, check a confirmation screen, then confirm. It cannot be more than the remaining coverage.
- Reject: a reason is required, for example "policy does not cover this damage" or "error in the form".

## 6. SMART CONTRACT AND BLOCKCHAIN

- Run a private blockchain as its own service. Its data must survive restarts.
- Adapt the existing contract so payment happens after officer approval, not from the trigger alone.
- On submission: record the claim.
- On approval: automatically pay the approved amount from the insurer's account to the farmer's account using a test rupee token, and create a matching simulated bank transaction. No real money.
- On rejection: record the reason and send it to the farmer.
- Keep each claim and its payment or rejection under one claim ID. Each claim can be decided once and paid once.

Store on the blockchain:
- Claim ID, policy ID, field ID, crop, cause, damage date, damage % (or "manual")
- Approved amount, transaction number, transaction date and time
- Rejection reason type
- Hashes of the photos, the account number and the full rejection reason

Store only in the database and file storage:
- Names, phone numbers, account numbers, photos and the full rejection text

Add a "Verify" button that compares the database with the blockchain and shows if anything was changed.

## 7. TECH AND SERVER

- React for both portals, FastAPI for the backend, PostgreSQL for the database, Solidity for the smart contracts.
- Everything starts with one docker compose command.
- Use the GPU if available, otherwise the CPU. It must work on CPU with 8 GB RAM, because the online server has no GPU.
- Hash passwords, limit repeated login attempts, check roles on the server, and make sure farmers can see only their own data.
- Demo data: 3 policies, 6 farmers with plots, 1 officer, and claims in every status. Use only fictional people and details.

## 8. DESIGN

- Make one shared design system: colours, fonts, spacing, buttons, cards, status badges. It should look like a finished, trustworthy product, not a default template.
- Farmer portal on a phone: bottom navigation, short step-by-step claim form, large buttons, simple words, one main action per screen.
- Officer portal on desktop: side navigation, clear tables, with claim evidence and the decision side by side. On a phone, tables become cards.
- Every page needs proper loading, empty, error and offline states. Never lose a half-filled claim form if the network drops.
- Good contrast, readable text, buttons easy to tap, and full keyboard use on desktop.
- Check every page at 360, 390, 768, 1024 and 1440 px widths. Take screenshots, look at them, and fix overlaps, cut-off text and sideways scrolling before calling a page done.

## 9. ERROR-PROOFING

Write unit, API, smart contract and full browser tests. Run the main flows at both phone and desktop sizes. Also test:
- Double-clicking submit or approve
- Network lost during upload
- Corrupt, very large or wrong-type images
- Model service or blockchain being down
- Two officers deciding the same claim at once
- Expired policy, future damage date, or a duplicate claim for the same field and date
- Amount above coverage, or insurer balance too low
- Expired login, or a farmer opening another farmer's claim link
- Restarting everything in the middle of a payment

Rules
- If the blockchain is down, save the claim as "Waiting" and retry. Never show it as recorded until it is confirmed.
- Never skip a failing test, fake a result, or say something works without running it.
- After steps 5, 6 and 9, have a separate reviewer agent that did not write the code check for bugs, security problems and missing requirements. Fix what it finds.
- Keep docs/TEST_REPORT.md with what was tested, the results, and anything still not working.

## 10. GITHUB (PUBLIC REPO)

- The GitHub CLI is already logged in. Check that it is the right account.
- Create a PUBLIC repo named crop-insurance-platform. If that name is taken in my account, use crop-insurance-platform-final and tell me.
- Friends added as collaborators can edit and push directly. If the usernames are blank, skip invites and show me how to add people later.
- Commit and push after every working step with a clear message. Pull the latest changes first, and never overwrite my friends' work.
- Run the tests with GitHub Actions on every push.
- Check every commit before pushing. Never push passwords, keys, .env files, real names, phone numbers, register numbers, bank details or personal photos. Provide a .env.example.
- Do not push datasets. Upload model weights or sample images only if the Agriculture-Vision licence clearly allows public sharing. If it is unclear, keep them out of GitHub, explain in the README where to put them, and continue.
- If allowed weights are too large, attach them to a GitHub Release with a download script.
- Keep README, CONTRIBUTING, CHANGELOG and PROGRESS files updated, so anyone can run the project and a new session can continue it.
- Save this prompt as docs/SPEC.md without the folder paths and usernames.

## 11. HOSTING

Stage 1: my PC (part of steps 1 to 9)
- Run with docker compose, plus a free HTTPS tunnel script that gives me a public link, so I can open both portals on any phone.

Stage 2: AWS (step 10 only)
- When steps 1 to 9 are done, stop and tell me to create my AWS account. When I say it is ready:
- Set up the AWS CLI and open my browser so I can sign in.
- Use the AWS Free plan only. Never upgrade to the paid plan or add a payment method.
- Create one server in Mumbai with about 8 GB RAM, using a size the Free plan allows. Tell me how long my credit will last before creating it.
- Deploy the same docker compose setup with a free subdomain and automatic HTTPS. Only the website and SSH may be reachable from the internet.
- Give me simple one-command scripts to start, stop, update and back up the server, so it runs only when I need it.
- Use online demo passwords different from the README. Keep all AWS keys out of the code and GitHub.

## 12. ORDER OF WORK

1. Check the old project quickly and copy what is useful
2. Architecture, database tables, design system, project setup, repo, demo data
3. Login and home pages for both portals
4. Claim form, uploads, flood model and results
5. Smart contracts and claim recording
6. Officer approval, payment and rejection
7. Farmer status page, resubmission and notifications
8. Verify button and phone testing through the tunnel
9. Full testing, separate review, design polish and README
10. Go online on AWS (stop and tell me first)

After each step: test it, fix problems, push it, tell me in simple words what works and how to check it, then continue straight to the next step.

## 13. DONE WHEN

- A farmer can register and submit a claim from a phone.
- A flood claim with an aerial image shows the damage map and %.
- The officer can approve or reject, and the farmer sees the payment or the reason.
- Editing a claim directly in the database makes Verify show it was changed.
- All tests pass, and both portals look right on phone and desktop.
- Anyone can clone the repo and run it using only the README.

When step 9 is done, give me: the public links for both portals, the demo logins, how to open it on my phone, the GitHub link, and an honest list of anything still weak or unfinished.
