const { expect } = require("chai");
const { ethers } = require("hardhat");
const { loadFixture, time } = require("@nomicfoundation/hardhat-toolbox/network-helpers");

const MANUAL = 65535;
const h = (text) => ethers.id(text);
const key = (id) => ethers.keccak256(ethers.toUtf8Bytes(id));
const rupees = (n) => BigInt(n) * 100n;
const DAY = 86400;

async function deploy() {
  const [admin, recorder, decider, farmer, stranger] = await ethers.getSigners();
  const token = await (await ethers.getContractFactory("TestRupee")).deploy(admin.address);
  const registry = await (await ethers.getContractFactory("PolicyRegistry")).deploy(admin.address);
  const vault = await (await ethers.getContractFactory("PayoutVault")).deploy(admin.address, token.target);
  const claims = await (await ethers.getContractFactory("ClaimManager")).deploy(admin.address, registry.target, vault.target);
  await registry.grantRole(await registry.REGISTRAR_ROLE(), recorder.address);
  await registry.grantRole(await registry.CLAIMS_ROLE(), claims.target);
  await vault.grantRole(await vault.CLAIMS_ROLE(), claims.target);
  await claims.grantRole(await claims.RECORDER_ROLE(), recorder.address);
  await claims.grantRole(await claims.DECIDER_ROLE(), decider.address);
  await token.mint(vault.target, rupees(1_000_000));

  const now = await time.latest();
  await registry
    .connect(recorder)
    .registerPolicy("PN-1", "FLOOD", "FLD-1", farmer.address, rupees(100_000), 2000, now - 60 * DAY, now + 60 * DAY);
  const input = (over = {}) => ({
    claimId: "CLM-1", policyId: "PN-1", fieldId: "FLD-1", crop: "paddy", cause: "flood",
    damageDate: now - 2 * DAY, damageDay: 20260110, damageBps: 4200,
    photosHash: h("photos"), accountHash: h("account"), detailsHash: h("details"), previousClaimId: "", ...over,
  });
  const submit = (over) => claims.connect(recorder).submitClaim(input(over));
  return { admin, recorder, decider, farmer, stranger, token, registry, vault, claims, now, input, submit };
}

describe("PolicyRegistry", () => {
  it("stores the terms and refuses the same policy twice", async () => {
    const { registry, recorder, farmer, now } = await loadFixture(deploy);
    const p = await registry.getPolicy("PN-1");
    expect(p.farmer).to.equal(farmer.address);
    expect(p.sumInsured).to.equal(rupees(100_000));
    expect(p.fieldId).to.equal("FLD-1");
    await expect(
      registry.connect(recorder).registerPolicy("PN-1", "X", "FLD-1", farmer.address, 1, 0, now, now + 1)
    ).to.be.revertedWithCustomError(registry, "PolicyExists");
  });

  it("refuses bad terms and unauthorised callers", async () => {
    const { registry, recorder, stranger, farmer, now } = await loadFixture(deploy);
    const r = registry.connect(recorder);
    for (const args of [
      ["", "P", "F", farmer.address, 1, 0, now, now + 1],
      ["A", "P", "", farmer.address, 1, 0, now, now + 1],
      ["A", "P", "F", ethers.ZeroAddress, 1, 0, now, now + 1],
      ["A", "P", "F", farmer.address, 0, 0, now, now + 1],
      ["A", "P", "F", farmer.address, 1, 10001, now, now + 1],
      ["A", "P", "F", farmer.address, 1, 0, now, now],
    ]) await expect(r.registerPolicy(...args)).to.be.revertedWithCustomError(registry, "BadTerms");
    await expect(
      registry.connect(stranger).registerPolicy("A", "P", "F", farmer.address, 1, 0, now, now + 1)
    ).to.be.revertedWithCustomError(registry, "AccessControlUnauthorizedAccount");
    await expect(registry.connect(recorder).useCoverage("PN-1", 1))
      .to.be.revertedWithCustomError(registry, "AccessControlUnauthorizedAccount");
  });
});

describe("Recording a claim", () => {
  it("records every field and emits an event", async () => {
    const { claims, submit } = await loadFixture(deploy);
    await expect(submit()).to.emit(claims, "ClaimRecorded").withArgs(key("CLM-1"), "CLM-1", "PN-1", "FLD-1", 4200);
    const [claim, decision] = await claims.getClaim("CLM-1");
    expect(claim.data.crop).to.equal("paddy");
    expect(claim.data.cause).to.equal("flood");
    expect(claim.data.photosHash).to.equal(h("photos"));
    expect(claim.data.accountHash).to.equal(h("account"));
    expect(claim.state).to.equal(1n);
    expect(decision.amount).to.equal(0n);
    expect(await claims.claimCount()).to.equal(1n);
  });

  it("accepts a claim without a damage % as manual", async () => {
    const { claims, submit } = await loadFixture(deploy);
    await submit({ damageBps: MANUAL, cause: "drought" });
    expect((await claims.getClaim("CLM-1"))[0].data.damageBps).to.equal(BigInt(MANUAL));
  });

  it("refuses wrong or incomplete claims", async () => {
    const { claims, registry, submit, now } = await loadFixture(deploy);
    await expect(submit({ claimId: "" })).to.be.revertedWithCustomError(claims, "BadClaim");
    await expect(submit({ crop: "" })).to.be.revertedWithCustomError(claims, "BadClaim");
    await expect(submit({ cause: "" })).to.be.revertedWithCustomError(claims, "BadClaim");
    await expect(submit({ photosHash: ethers.ZeroHash })).to.be.revertedWithCustomError(claims, "BadClaim");
    await expect(submit({ accountHash: ethers.ZeroHash })).to.be.revertedWithCustomError(claims, "BadClaim");
    await expect(submit({ damageBps: 10001 })).to.be.revertedWithCustomError(claims, "BadClaim");
    await expect(submit({ policyId: "NOPE" })).to.be.revertedWithCustomError(registry, "UnknownPolicy");
    await expect(submit({ fieldId: "FLD-9" })).to.be.revertedWithCustomError(claims, "FieldNotOnPolicy");
    await expect(submit({ damageDate: now + 30 * DAY })).to.be.revertedWithCustomError(claims, "FutureDamageDate");
    await expect(submit({ damageDate: now - 90 * DAY })).to.be.revertedWithCustomError(claims, "OutsideCoverDates");
  });

  it("refuses the same claim ID, and a second claim for the same field and day", async () => {
    const { claims, submit } = await loadFixture(deploy);
    await submit();
    await expect(submit()).to.be.revertedWithCustomError(claims, "ClaimExists");
    await expect(submit({ claimId: "CLM-2" })).to.be.revertedWithCustomError(claims, "DuplicateForFieldAndDay");
    await submit({ claimId: "CLM-2", damageDay: 20260111 });
  });

  it("only the recorder can record or update", async () => {
    const { claims, stranger, decider, input, submit } = await loadFixture(deploy);
    for (const who of [stranger, decider])
      await expect(claims.connect(who).submitClaim(input())).to.be.revertedWithCustomError(claims, "AccessControlUnauthorizedAccount");
    await submit();
    await expect(claims.connect(decider).updateEvidence("CLM-1", 1, h("a"), h("b")))
      .to.be.revertedWithCustomError(claims, "AccessControlUnauthorizedAccount");
  });

  it("evidence can be updated until the decision, not after", async () => {
    const { claims, recorder, decider, submit } = await loadFixture(deploy);
    await submit({ damageBps: MANUAL });
    await expect(claims.connect(recorder).updateEvidence("CLM-1", 3100, h("p2"), h("d2")))
      .to.emit(claims, "EvidenceUpdated").withArgs(key("CLM-1"), 3100, h("p2"), h("d2"));
    expect((await claims.getClaim("CLM-1"))[0].data.damageBps).to.equal(3100n);
    await claims.connect(decider).rejectClaim("CLM-1", "form_error", h("why"), "OFF-1");
    await expect(claims.connect(recorder).updateEvidence("CLM-1", 1, h("p"), h("d")))
      .to.be.revertedWithCustomError(claims, "AlreadyDecided");
  });
});

describe("Officer decision", () => {
  it("does not pay on the damage figure alone", async () => {
    const { token, farmer, submit } = await loadFixture(deploy);
    await submit({ damageBps: 10000 });
    expect(await token.balanceOf(farmer.address)).to.equal(0n);
  });

  it("approval pays the exact amount from the insurer to the farmer in one step", async () => {
    const { claims, vault, token, registry, decider, farmer, submit } = await loadFixture(deploy);
    await submit();
    const amount = rupees(50_000);
    await expect(claims.connect(decider).approveClaim("CLM-1", amount, "TXN-1", "OFF-1"))
      .to.emit(claims, "ClaimApproved").withArgs(key("CLM-1"), "CLM-1", farmer.address, amount, "TXN-1", "OFF-1")
      .and.to.emit(vault, "Paid").withArgs(key("CLM-1"), farmer.address, amount);
    expect(await token.balanceOf(farmer.address)).to.equal(amount);
    expect(await vault.balance()).to.equal(rupees(950_000));
    expect(await registry.remainingCoverage("PN-1")).to.equal(rupees(50_000));
    const [claim, decision] = await claims.getClaim("CLM-1");
    expect(claim.state).to.equal(2n);
    expect(decision.transactionNumber).to.equal("TXN-1");
    expect(decision.decidedAt).to.be.greaterThan(0n);
  });

  it("an officer may approve a manual claim or one below the trigger", async () => {
    const { claims, decider, token, farmer, submit } = await loadFixture(deploy);
    await submit({ damageBps: MANUAL });
    await claims.connect(decider).approveClaim("CLM-1", 100, "TXN-1", "OFF-1");
    await submit({ claimId: "CLM-2", damageBps: 100, damageDay: 20260111 });
    await claims.connect(decider).approveClaim("CLM-2", 200, "TXN-2", "OFF-1");
    expect(await token.balanceOf(farmer.address)).to.equal(300n);
  });

  it("each claim is decided once and paid once", async () => {
    const { claims, decider, token, farmer, submit } = await loadFixture(deploy);
    await submit();
    const d = claims.connect(decider);
    await d.approveClaim("CLM-1", 100, "TXN-1", "OFF-1");
    await expect(d.approveClaim("CLM-1", 100, "TXN-2", "OFF-2")).to.be.revertedWithCustomError(claims, "AlreadyDecided");
    await expect(d.rejectClaim("CLM-1", "other", h("x"), "OFF-2")).to.be.revertedWithCustomError(claims, "AlreadyDecided");
    expect(await token.balanceOf(farmer.address)).to.equal(100n);
  });

  it("never pays more than the remaining coverage, across several claims", async () => {
    const { claims, registry, decider, submit } = await loadFixture(deploy);
    const d = claims.connect(decider);
    await submit();
    await expect(d.approveClaim("CLM-1", rupees(100_000) + 1n, "TXN-1", "OFF-1"))
      .to.be.revertedWithCustomError(registry, "AboveRemainingCoverage");
    await d.approveClaim("CLM-1", rupees(70_000), "TXN-1", "OFF-1");
    await submit({ claimId: "CLM-2", damageDay: 20260111 });
    await expect(d.approveClaim("CLM-2", rupees(30_001), "TXN-2", "OFF-1"))
      .to.be.revertedWithCustomError(registry, "AboveRemainingCoverage").withArgs(rupees(30_001), rupees(30_000));
    await d.approveClaim("CLM-2", rupees(30_000), "TXN-2", "OFF-1");
    expect(await registry.remainingCoverage("PN-1")).to.equal(0n);
  });

  it("a payment the insurer cannot afford changes nothing at all", async () => {
    const { claims, vault, registry, admin, decider, submit } = await loadFixture(deploy);
    await submit();
    await vault.connect(admin).withdraw(admin.address, rupees(1_000_000));
    await expect(claims.connect(decider).approveClaim("CLM-1", 100, "TXN-1", "OFF-1"))
      .to.be.revertedWithCustomError(vault, "InsurerBalanceTooLow");
    expect(await claims.stateOf("CLM-1")).to.equal(1n);
    expect(await registry.remainingCoverage("PN-1")).to.equal(rupees(100_000));
    expect(await claims.claimForTransaction(key("TXN-1"))).to.equal(ethers.ZeroHash);
  });

  it("refuses a zero amount, missing details and a reused transaction number", async () => {
    const { claims, decider, submit } = await loadFixture(deploy);
    const d = claims.connect(decider);
    await submit();
    await expect(d.approveClaim("CLM-1", 0, "TXN-1", "OFF-1")).to.be.revertedWithCustomError(claims, "BadClaim");
    await expect(d.approveClaim("CLM-1", 1, "", "OFF-1")).to.be.revertedWithCustomError(claims, "BadClaim");
    await expect(d.approveClaim("CLM-1", 1, "TXN-1", "")).to.be.revertedWithCustomError(claims, "BadClaim");
    await expect(d.rejectClaim("CLM-1", "", h("x"), "OFF-1")).to.be.revertedWithCustomError(claims, "BadClaim");
    await expect(d.rejectClaim("CLM-1", "other", ethers.ZeroHash, "OFF-1")).to.be.revertedWithCustomError(claims, "BadClaim");
    await d.approveClaim("CLM-1", 1, "TXN-1", "OFF-1");
    await submit({ claimId: "CLM-2", damageDay: 20260111 });
    await expect(d.approveClaim("CLM-2", 1, "TXN-1", "OFF-1")).to.be.revertedWithCustomError(claims, "TransactionNumberUsed");
  });

  it("only the decider can decide, and nobody else can move money", async () => {
    const { claims, vault, token, recorder, stranger, farmer, submit } = await loadFixture(deploy);
    await submit();
    for (const who of [stranger, recorder, farmer]) {
      await expect(claims.connect(who).approveClaim("CLM-1", 1, "T", "O")).to.be.revertedWithCustomError(claims, "AccessControlUnauthorizedAccount");
      await expect(claims.connect(who).rejectClaim("CLM-1", "r", h("x"), "O")).to.be.revertedWithCustomError(claims, "AccessControlUnauthorizedAccount");
      await expect(vault.connect(who).pay(h("x"), who.address, 1)).to.be.revertedWithCustomError(vault, "AccessControlUnauthorizedAccount");
      await expect(vault.connect(who).withdraw(who.address, 1)).to.be.revertedWithCustomError(vault, "AccessControlUnauthorizedAccount");
      await expect(token.connect(who).mint(who.address, 1)).to.be.revertedWithCustomError(token, "AccessControlUnauthorizedAccount");
    }
    await expect(claims.connect(stranger).getClaim("NOPE")).to.be.revertedWithCustomError(claims, "UnknownClaim");
  });
});

describe("Rejection and resubmission", () => {
  it("stores the reason type and only the fingerprint of the full text", async () => {
    const { claims, decider, submit } = await loadFixture(deploy);
    await submit();
    await expect(claims.connect(decider).rejectClaim("CLM-1", "form_error", h("full text"), "OFF-1"))
      .to.emit(claims, "ClaimRejected").withArgs(key("CLM-1"), "CLM-1", "form_error", h("full text"), "OFF-1");
    const [claim, decision] = await claims.getClaim("CLM-1");
    expect(claim.state).to.equal(3n);
    expect(decision.reasonHash).to.equal(h("full text"));
    expect(decision.amount).to.equal(0n);
  });

  it("a rejected claim can be corrected once, for the same field and day", async () => {
    const { claims, decider, submit } = await loadFixture(deploy);
    await submit();
    await expect(submit({ claimId: "CLM-2", damageDay: 20260111, previousClaimId: "CLM-1" }))
      .to.be.revertedWithCustomError(claims, "PreviousClaimNotRejected");
    await claims.connect(decider).rejectClaim("CLM-1", "form_error", h("x"), "OFF-1");
    await submit({ claimId: "CLM-2", previousClaimId: "CLM-1" });
    expect(await claims.correctedBy(key("CLM-1"))).to.equal(key("CLM-2"));
    await expect(submit({ claimId: "CLM-3", damageDay: 20260112, previousClaimId: "CLM-1" }))
      .to.be.revertedWithCustomError(claims, "PreviousClaimAlreadyCorrected");
    // the first claim stays rejected for good
    await expect(claims.connect(decider).approveClaim("CLM-1", 1, "T", "O")).to.be.revertedWithCustomError(claims, "AlreadyDecided");
  });
});
