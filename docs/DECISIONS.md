# Decisions

Short notes on what was chosen and why. Newest topics can be added at the end.

## Blockchain

- **Hyperledger Besu with QBFT, one validator.** A real, maintained client with instant finality, free transactions and its data in a Docker volume. Tested: killed hard after a transaction, the data was still there. Development nodes such as Hardhat or Ganache lose or fake too much; they are used only in tests.
- **No empty blocks.** `emptyblockperiodseconds` is 30, so an idle chain does not fill the disk. A transaction is confirmed in about one second.
- **Four contracts**, adapted from our prototype: `TestRupee` (play money, two decimals = paise), `PolicyRegistry` (terms and how much was paid), `PayoutVault` (the insurer's account), `ClaimManager` (one record and one decision per claim).
- **Payment follows the officer, not the trigger.** The prototype paid automatically above a damage limit. Now `approveClaim` pays in the same transaction, so a claim is approved and paid, or neither.
- **The damage % is guidance.** The contract accepts an approval below the trigger or without a number, because the officer decides.
- **Separate keys** for set-up (admin), recording (recorder) and decisions (decider). Farmers do not need a crypto wallet: each has a test-rupee account derived from one server secret.
- **Hashes with a salt.** Account numbers are short enough to guess by trying all of them, so every farmer has a secret random salt that is mixed in first.
- **The compiled contracts are committed** (`blockchain/build/contracts.json`), so nobody needs a Solidity compiler to run the project. CI fails if they are out of date.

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
- **Wrong image type warning** uses a simple physical rule instead of another trained model: in infrared images the second and third channels move together, in colour images the first and second do. On 900 validation tiles of each type it never warned wrongly for infrared and 0.9 % of the time for colour; it notices 97 % of infrared images sent as colour and 77 % of the reverse.
- The weights and the dataset pictures are **not** in this repo: the Agriculture-Vision terms allow only non-commercial academic use and forbid posting the data. Without the weights everything else works, and flood claims go to manual assessment.

## Claims

- A corrected claim gets a **new claim ID** that points to the rejected one. "Decided once" stays true for every ID and the history stays readable. A rejected claim can be corrected once; the corrected one can be rejected and corrected again.
- A claim for a cause the policy does not cover can still be sent, with a clear warning. The officer decides.
- Claims are possible until 30 days after the end of a policy, if the damage happened while it was active.
- The flood scan starts as soon as the farmer adds an aerial image, so the result is usually there before the summary. Sending the claim does not have to wait for it.
- The officer's confirmation carries a version of the evidence. If something new arrived in the meantime, the officer is asked to look again.

## App

- One React project with two entry pages: `/` for farmers and `/officer/` for officers, sharing one design system.
- Login uses httpOnly cookies, one per portal, limited to that portal's API path. Requests that change something need a header that other websites cannot send.
- Money is always a whole number of paise. Dates are shown in Indian time.
- Demo phone numbers start with 555, which does not exist in India. Demo pictures are drawn by the computer (`backend/app/demo_images.py`).
- All passwords and keys are random for each installation and stay in Docker volumes. The demo logins are shown by a command, never written in the repo.
