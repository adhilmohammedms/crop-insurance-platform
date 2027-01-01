# Test report

Last full run: 1 January 2027, on GitHub (Ubuntu, Docker), where all tests run after every push. The run before it on a Windows 11 laptop (16 GB RAM, RTX 3050) with
Docker Desktop was on 29 December 2026, before the home page and the fixes of the third review.
No failing test was skipped or removed.

| What | Tests | Result |
|---|---|---|
| Smart contracts (Hardhat) | 18 | passed |
| API, worker and database, with a real PostgreSQL and a small test chain | 125 | passed |
| Flood engine and its server | 16 | passed |
| App logic: drafts, sending, money, dates | 20 | passed |
| Browser, phone size (Chrome engine, 390 px) | 25 | passed |
| Browser, desktop size (Chrome engine, 1440 px) | 21 | passed |
| Browser, iPhone 15 (WebKit, the engine of Safari) | 21 | passed |
| Every page at 360, 390, 768, 1024 and 1440 px: nothing sticks out, is cut off or too small to tap | 21 | passed |
| Blockchain and flood model switched off, worker killed during a payment | 2 | passed |

The browser tests use the complete platform: real Besu blockchain, database, worker and web server. Only the flood model is a stand-in with a known answer.

## Difficult situations that are tested

| Situation | What happens |
|---|---|
| Double click on *Send* or *Pay* | One claim, one decision, one payment |
| Network lost during an upload, or before sending | Everything stays on the phone and is sent later, once |
| The answer to "Send" gets lost, then the farmer changes something | The app says that the first version has arrived |
| Photos deleted on the server because the claim was finished much later | They are sent again from the phone |
| Two farmers on one phone, login runs out | Nothing of the first is shown to, or sent by, the second |
| Same draft in two windows | The newest window goes on |
| App opened without internet, or while the server does not answer | Opens with the last saved pages and says so |
| Broken, huge, wrong-type and "decompression bomb" pictures | Refused with a clear message |
| Phone photo used as an aerial image, wrong image type chosen | Refused, or a warning |
| Blockchain down | Claims and decisions wait and are never shown as recorded or paid. Afterwards they go through once |
| Worker killed in the middle of a payment, restart at every step of a transaction | Paid exactly once |
| Two officers decide at the same moment | The first counts, the other one is told |
| New evidence while the officer confirms | The officer has to look again |
| Amount above the cover, insurer's account too low | Refused. If the contract refuses later, the decision is taken back |
| Expired policy, future date, too late, same claim twice | Refused with the reason |
| Opening somebody else's claim or picture, or an officer page as a farmer | Refused |
| 28 different changes to stored values, or a picture on the disk, changed behind the platform's back | *Verify* shows which one |
| Edited claim, then new evidence added to make the edit official | The blockchain update is refused, nothing can be paid |
| Blockchain replaced, or an old database restored | Recording and paying stop, the officers see why |
| Restored database forgot a payment, another officer decides again | The old decision is taken from the blockchain, nothing is paid twice |
| Blockchain lost its newest records, among them a payment (power cut) | Everything stops, one command writes them again, paid and announced once |
| Blockchain refused a claim while new evidence was waiting | *Record again* works |
| Bank account changed in the database after the payment was sent | The bank entry waits for the recorded account, other claims go on |
| The worker finishes something while *Verify* is reading | No false alarm |
| Guessing passwords | Limited, without locking out the real person |

## Flood model

Accuracy was measured on the **validation** split only (1,581 tiles of 512 × 512, fields in the USA). The sealed test split was not used.

| Model | Flood IoU, 2 views (used) | Flood IoU, 8 views | Export difference (limit 0.001) |
|---|---|---|---|
| infrared | 0.7576 | 0.7600 | 0.00106, **just missed** |
| colour | 0.7291 | 0.7323 | 0.00011 |

| Image | Processor (laptop) | Graphics card (RTX 3050) |
|---|---|---|
| 1024 × 1024 | 8 s | 2 s |
| 9000 × 6600 (59 megapixels, 1 view) | 227 s, 2.8 of 3 GB memory | not measured |

Processor and graphics card gave the same percentage on the picture that was run on both (8.65 %).

**A real miss:** on one of eight larger validation images the model found 31.7 % flood where the experts had marked 69.3 %. This is why both models are called
experimental and the officer decides.

## Separate reviews

Two reviewers who did not write the code checked the platform, one the server, contracts and payments, the other the apps, flood model and guides. They reported
more than 50 points. Among the serious ones: a replaced blockchain was not noticed, *Verify* could be switched off by editing the database, unsent photos were lost after
three days, and drafts could be mixed up on a shared phone. All serious ones were fixed, and tests for them were added.

A third reviewer then checked only these fixes. No way to pay twice was found, but ten points were: among them two rare situations in which a claim was stuck for
ever, and a secret in the public part of the server with which the test money of farmers could have been moved. All ten were fixed, with tests where
a program can check them.

## Seen once and not explained

The flood model service crashed once inside the ONNX Runtime library during early tests. It restarted by itself and the check was repeated, as planned. It did not
happen again in 286 further runs.

## Not tested

- **A physical phone.** Phone sizes and the iPhone engine were tested on a computer, and the public link was opened with a simulated phone.
- **A push notification arriving on a real phone.** Creating and sending one is tested up to the notification service.
- Accuracy on Indian fields. There was no labelled data for it.
- Many people at the same time, and running for weeks.
