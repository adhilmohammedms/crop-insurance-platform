# Decisions

Short notes on what was chosen and why. Newest topics can be added at the end.

## Blockchain

- **Hyperledger Besu with QBFT, one validator.** A real, maintained client with instant finality, free transactions and its data in a Docker volume. Tested: killed hard after a transaction, the data was still there. Development nodes such as Hardhat or Ganache lose or fake too much; they are used only in tests.
- **No empty blocks.** `emptyblockperiodseconds` is 30, so an idle chain does not fill the disk. A transaction is confirmed in about one second.
- **Four contracts**, adapted from our prototype: `TestRupee` (play money, two decimals = paise), `PolicyRegistry` (terms and how much was paid), `PayoutVault` (the insurer's account), `ClaimManager` (one record and one decision per claim).
- **Payment follows the officer, not the trigger.** The prototype paid automatically above a damage limit. Now `approveClaim` pays in the same transaction, so a claim is approved and paid, or neither.
- **The damage % is guidance.** The contract accepts an approval below the trigger or without a number, because the officer decides.
- **Separate keys** for set-up (admin), recording (recorder) and decisions (decider). Farmers do not need a crypto wallet: each has a test-rupee account derived from one secret that only the worker has.
- **Hashes with a salt.** Account numbers are short enough to guess by trying all of them, so every farmer has a secret random salt that is mixed in first.
- **The compiled contracts are committed** (`blockchain/build/contracts.json`), so nobody needs a Solidity compiler to run the project. CI fails if they are out of date.

## Verify, and what cannot be covered up

- **What is compared:** status, cause, crop, damage, dates, amounts, transaction numbers, the policy and its terms, the payment, and hashes of the description, the account number, the rejection text and every picture (also the smaller version that is shown on the screen). Names and phone numbers are personal data and never go on the chain, so they are not part of it. The page says so.
- **It always asks the chain.** It does not trust the "recorded" mark in the database, because that mark could be edited too.
- **Evidence can only grow.** New evidence (an aerial image, another flood check) is written to the chain only if everything recorded before is still there unchanged. Otherwise the update is refused, so nobody can edit a claim and then make the edit official by adding a picture. Before a payment the claim is verified once more.
- **A difference is looked at twice.** The worker may finish something while the values are being read. *Verify* reports a change only if it is still the same when everything is read again.
- **Database and blockchain belong together.** The database remembers the first block with our contracts. If the chain was replaced or emptied, or an older database was restored next to a newer chain, all recording and paying stops and the officers see why. If the chain already holds a decision that a restored database forgot, that decision is adopted and nothing is paid again. Back up both together.
- **A chain that lost its newest records is noticed too.** After a power cut the database can know a little more than the chain. Before writing anything, the worker checks that the chain still has the newest transaction. If not, everything stops. `repair-chain` writes the missing records again, in the old order and without paying or announcing anything twice. It is a command and does not run by itself, because it has to trust the database, and the platform should never rewrite the chain silently.
- **The contracts were not changed for this.** Everything above is checked by the server, so existing installations keep their chain.

## Never paying twice

- Claims and decisions are saved together with a *job* in one database transaction. A worker sends the jobs to the chain, one at a time.
- Before sending, it asks the chain whether the result is already there. The signed transaction is stored **before** it is sent; after a crash the same one is sent again, and the chain accepts it only once.
- A claim is shown as recorded, approved or rejected only after the chain has confirmed it. Until then the farmer sees "Pending" and the officer sees "Waiting for the blockchain".
- If the contract refuses (for example, the insurer's balance is too low), the decision is taken back, the claim is pending again and the officer is told why.

## Flood model

- The model runs in its own service, one scan at a time, on the GPU if available, otherwise on the CPU.
- It has four classes: healthy, storm, flood, outside. **Storm is never reported**: its validation score was 0.07 IoU. A pixel labelled storm counts as ordinary crop.
- Flood % = flooded pixels ÷ crop pixels. If no crop is found there is no percentage.
- **2 averaged views instead of 8.** Measured on the 1,581 validation tiles:

  | views | infrared flood IoU | colour flood IoU | work |
  |---|---|---|---|
  | 1 | 0.7547 | 0.7252 | 1× |
  | **2** | **0.7576** | **0.7291** | **2×** |
  | 4 | 0.7566 | 0.7289 | 4× |
  | 8 | 0.7600 | 0.7323 | 8× |

  Going from 8 to 2 loses 0.24 points (infrared) and 0.32 points (colour) and is four times faster. A 1024 × 1024 image takes about 7 seconds on a laptop CPU. `SCAN_VIEWS` changes it.
- **Both models stay "Experimental".** Exporting to ONNX must not change the probabilities by more than 0.001. The colour model passes (0.00011). The infrared model just misses the limit (0.00106, same class on 99.99 % of pixels). The limit was not loosened.
- The sealed test split was never used.
- **Wrong image type warning** uses a simple physical rule instead of another trained model: in infrared images the second and third channels move together, in colour images the first and second do. On 900 validation tiles of each type it never warned wrongly for infrared and 0.9 % of the time for colour; it notices 97 % of infrared images sent as colour and 77 % of the reverse. The check right after an upload uses the smaller preview, which gave the same answer for 587 of 600 tiles and no wrong warning for infrared.
- The weights and the dataset pictures are **not** in this repo: the Agriculture-Vision terms allow only non-commercial academic use and forbid posting the data. Without the weights everything else works, and flood claims go to manual assessment.

## Claims

- A corrected claim gets a **new claim ID** that points to the rejected one. "Decided once" stays true for every ID and the history stays readable. A rejected claim can be corrected once; the corrected one can be rejected and corrected again.
- A claim for a cause the policy does not cover can still be sent, with a clear warning. The officer decides.
- Claims are possible until 30 days after the end of a policy, if the damage happened while it was active.
- The flood scan starts as soon as the farmer adds an aerial image, so the result is usually there before the summary. Sending the claim does not have to wait for it.
- The officer's confirmation carries a version of the evidence. If something new arrived in the meantime, the officer is asked to look again.
- If the blockchain refuses a claim, a decision made before is taken back and the officer can press "Record again" once the cause is repaired.
- **The flood share is shown as a range of 5 points**, for example 40–45 % instead of 44.7 %, because one decimal would promise more than the model can do.
  - The limits of the policies are multiples of 5, so a range never lies on both sides of a limit: 19.97 % is 15–20 %, below a limit of 20 %.
  - The exact number is still stored, written on the blockchain and compared by *Verify*. It is shown only if the two differ.
  - **The range is not a guarantee.** On 317 validation tiles with flood (every third one), the share the experts marked was inside the range shown for 41 % of the infrared and 32 % of the colour tiles. It was at most 10 points away from the model's number for 79 % and 74 %. So every result says "estimated", and that the real share can be lower or higher. (`tools/model_eval/range_vs_truth.py`)
- The officer can enter the size of a pixel on the ground. Only then the flooded area is shown in hectares. It is never guessed.

## Unsent claims and shared phones

- The phone keeps its own copy of every picture until the claim has arrived. The server deletes pictures that nobody used for 30 days; the app then sends them again.
- A draft belongs to one farmer. The app tells the server for whom it is sending, and the server refuses if somebody else logged in on the same phone. Saved pages are deleted when the farmer changes.
- One draft is open in one window at a time. The newest window goes on, the older one says so.
- If the answer to "Send" got lost and the farmer then changed something, the app says that the first version has arrived instead of silently dropping the change.

## Security

- The part that can be reached from the internet (the API) has no key of the blockchain at all and cannot sign notifications. Only the worker has the keys.
- **What this does not stop:** the API writes decisions into the database, and the worker carries them out. Somebody who takes over the API completely could therefore still enter a decision in an officer's name. It would be visible on the chain with amount, time and officer. Preventing it would need a signature from the officer's own device.
- Uploads are refused before they are read if nobody is logged in, and every request has a size limit that counts the bytes really received.
- Wrong passwords block the address they come from. They block the whole account only for addresses from which it was never used, so nobody can lock out a farmer or an officer on purpose.
- Notifications are sent only to the known services of Google, Mozilla, Apple and Microsoft, never to an address of somebody's choice.
- Large pictures are opened one at a time and shrunk in strips, so a 60 megapixel image does not need more memory than the containers have.

## Left out on purpose

- The old project had a research page with training curves and sample pictures. The samples come from the dataset, which may not be shown on a website, so the page was not taken over. The measured numbers are in this file.
- Storm detection (see above) and automatic payment without an officer.

## App

- One React project with two entry pages: `/` for farmers and `/officer/` for officers, sharing one design system.
- Whoever opens the website without being logged in sees a home page (`/welcome`) with one button per portal. The farmer app itself stays at `/`, because the installed app, its offline copy and its notifications belong to that address. A farmer who is logged in therefore goes straight to the app, and a link to a claim still asks for the login and then opens that claim.
- Login uses httpOnly cookies, one per portal, limited to that portal's API path. Requests that change something need a header that other websites cannot send.
- Money is always a whole number of paise. Dates are shown in Indian time.
- Demo phone numbers start with 555, which does not exist in India. Demo pictures are drawn by the computer (`backend/app/demo_images.py`).
- All passwords and keys are random for each installation and stay in Docker volumes. The demo logins are shown by a command, never written in the repo.
