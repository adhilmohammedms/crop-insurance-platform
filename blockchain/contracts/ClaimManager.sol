// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {AccessControl} from "@openzeppelin/contracts/access/AccessControl.sol";
import {PolicyRegistry} from "./PolicyRegistry.sol";
import {PayoutVault} from "./PayoutVault.sol";

/**
 * @title ClaimManager
 * @notice One permanent record per claim: what was reported, then exactly one decision.
 *
 *         Adapted from the prototype. There, a damage figure above the trigger paid automatically.
 *         Here nothing is paid until an insurance officer approves an amount. Approval and payment
 *         happen in one transaction, so a claim can never be approved without being paid or be
 *         paid twice.
 *
 *         Photos, account numbers and the full rejection text are stored as fingerprints (hashes)
 *         only. Personal details never reach the chain.
 */
contract ClaimManager is AccessControl {
    bytes32 public constant RECORDER_ROLE = keccak256("RECORDER_ROLE"); // backend, records claims
    bytes32 public constant DECIDER_ROLE = keccak256("DECIDER_ROLE");   // backend, on an officer's decision

    /// @notice Damage value meaning "no measured damage %, assess manually".
    uint16 public constant MANUAL = type(uint16).max;
    uint16 public constant BPS = 10_000;

    enum State { None, Pending, Approved, Rejected }

    struct ClaimInput {
        string claimId;
        string policyId;
        string fieldId;
        string crop;
        string cause;
        uint64 damageDate;        // moment of damage, unix seconds
        uint32 damageDay;         // calendar day of damage (yyyymmdd), for duplicate checks
        uint16 damageBps;         // 0..10000, or MANUAL
        bytes32 photosHash;
        bytes32 accountHash;
        bytes32 detailsHash;
        string previousClaimId;   // set when a rejected claim is corrected and sent again
    }

    struct Claim {
        ClaimInput data;
        State state;
        uint64 submittedAt;
        uint64 evidenceUpdatedAt;
    }

    struct Decision {
        uint256 amount;            // paise, approvals only
        string transactionNumber;  // approvals only
        string reasonType;         // rejections only
        bytes32 reasonHash;        // rejections only
        string officerId;
        uint64 decidedAt;
    }

    PolicyRegistry public immutable registry;
    PayoutVault public immutable vault;
    uint256 public claimCount;

    mapping(bytes32 => Claim) private _claims;
    mapping(bytes32 => Decision) private _decisions;
    mapping(bytes32 => bytes32) public openClaimForFieldDay;  // field + day => claim key
    mapping(bytes32 => bytes32) public claimForTransaction;   // transaction number => claim key
    mapping(bytes32 => bytes32) public correctedBy;           // rejected claim => its corrected claim

    event ClaimRecorded(bytes32 indexed claimKey, string claimId, string policyId, string fieldId, uint16 damageBps);
    event EvidenceUpdated(bytes32 indexed claimKey, uint16 damageBps, bytes32 photosHash, bytes32 detailsHash);
    event ClaimApproved(
        bytes32 indexed claimKey, string claimId, address indexed farmer, uint256 amount, string transactionNumber, string officerId
    );
    event ClaimRejected(bytes32 indexed claimKey, string claimId, string reasonType, bytes32 reasonHash, string officerId);

    error BadClaim(string field);
    error ClaimExists(string claimId);
    error UnknownClaim(string claimId);
    error AlreadyDecided(string claimId, State state);
    error DuplicateForFieldAndDay();
    error OutsideCoverDates();
    error FutureDamageDate();
    error FieldNotOnPolicy();
    error PreviousClaimNotRejected();
    error PreviousClaimAlreadyCorrected();
    error TransactionNumberUsed(string transactionNumber);

    constructor(address admin, PolicyRegistry registry_, PayoutVault vault_) {
        _grantRole(DEFAULT_ADMIN_ROLE, admin);
        registry = registry_;
        vault = vault_;
    }

    // ------------------------------------------------------------ 1. record

    function submitClaim(ClaimInput calldata input) external onlyRole(RECORDER_ROLE) {
        if (bytes(input.claimId).length == 0) revert BadClaim("claimId");
        if (bytes(input.crop).length == 0) revert BadClaim("crop");
        if (bytes(input.cause).length == 0) revert BadClaim("cause");
        if (input.photosHash == bytes32(0)) revert BadClaim("photosHash");
        if (input.accountHash == bytes32(0)) revert BadClaim("accountHash");
        if (input.damageDay == 0) revert BadClaim("damageDay");
        _checkDamage(input.damageBps);

        bytes32 key = keccak256(bytes(input.claimId));
        if (_claims[key].state != State.None) revert ClaimExists(input.claimId);

        PolicyRegistry.Policy memory policy = registry.getPolicy(input.policyId);
        if (keccak256(bytes(policy.fieldId)) != keccak256(bytes(input.fieldId))) revert FieldNotOnPolicy();
        if (input.damageDate > block.timestamp) revert FutureDamageDate();
        if (input.damageDate < policy.startDate || input.damageDate > policy.endDate) revert OutsideCoverDates();

        bytes32 dayKey = _dayKey(input.fieldId, input.damageDay);
        if (openClaimForFieldDay[dayKey] != bytes32(0)) revert DuplicateForFieldAndDay();

        if (bytes(input.previousClaimId).length != 0) {
            bytes32 previous = keccak256(bytes(input.previousClaimId));
            if (_claims[previous].state != State.Rejected) revert PreviousClaimNotRejected();
            if (correctedBy[previous] != bytes32(0)) revert PreviousClaimAlreadyCorrected();
            correctedBy[previous] = key;
        }

        openClaimForFieldDay[dayKey] = key;
        Claim storage claim = _claims[key];
        claim.data = input;
        claim.state = State.Pending;
        claim.submittedAt = uint64(block.timestamp);
        claimCount++;
        emit ClaimRecorded(key, input.claimId, input.policyId, input.fieldId, input.damageBps);
    }

    /// @notice New evidence before the decision, for example an aerial image added by the officer.
    function updateEvidence(string calldata claimId, uint16 damageBps, bytes32 photosHash, bytes32 detailsHash)
        external
        onlyRole(RECORDER_ROLE)
    {
        (bytes32 key, Claim storage claim) = _pending(claimId);
        _checkDamage(damageBps);
        if (photosHash == bytes32(0)) revert BadClaim("photosHash");
        claim.data.damageBps = damageBps;
        claim.data.photosHash = photosHash;
        claim.data.detailsHash = detailsHash;
        claim.evidenceUpdatedAt = uint64(block.timestamp);
        emit EvidenceUpdated(key, damageBps, photosHash, detailsHash);
    }

    // ------------------------------------------------------------ 2. decide, once

    /// @notice Officer approval. Pays the amount from the insurer's account in the same transaction.
    function approveClaim(
        string calldata claimId,
        uint256 amount,
        string calldata transactionNumber,
        string calldata officerId
    ) external onlyRole(DECIDER_ROLE) {
        (bytes32 key, Claim storage claim) = _pending(claimId);
        if (amount == 0) revert BadClaim("amount");
        if (bytes(transactionNumber).length == 0) revert BadClaim("transactionNumber");
        if (bytes(officerId).length == 0) revert BadClaim("officerId");
        bytes32 transactionKey = keccak256(bytes(transactionNumber));
        if (claimForTransaction[transactionKey] != bytes32(0)) revert TransactionNumberUsed(transactionNumber);

        claimForTransaction[transactionKey] = key;
        claim.state = State.Approved;
        Decision storage decision = _decisions[key];
        decision.amount = amount;
        decision.transactionNumber = transactionNumber;
        decision.officerId = officerId;
        decision.decidedAt = uint64(block.timestamp);

        address farmer = registry.useCoverage(claim.data.policyId, amount);
        vault.pay(key, farmer, amount);
        emit ClaimApproved(key, claimId, farmer, amount, transactionNumber, officerId);
    }

    function rejectClaim(
        string calldata claimId,
        string calldata reasonType,
        bytes32 reasonHash,
        string calldata officerId
    ) external onlyRole(DECIDER_ROLE) {
        (bytes32 key, Claim storage claim) = _pending(claimId);
        if (bytes(reasonType).length == 0) revert BadClaim("reasonType");
        if (reasonHash == bytes32(0)) revert BadClaim("reasonHash");
        if (bytes(officerId).length == 0) revert BadClaim("officerId");

        claim.state = State.Rejected;
        Decision storage decision = _decisions[key];
        decision.reasonType = reasonType;
        decision.reasonHash = reasonHash;
        decision.officerId = officerId;
        decision.decidedAt = uint64(block.timestamp);
        // the farmer may correct the form and send it again for the same field and day
        delete openClaimForFieldDay[_dayKey(claim.data.fieldId, claim.data.damageDay)];
        emit ClaimRejected(key, claimId, reasonType, reasonHash, officerId);
    }

    // ------------------------------------------------------------ read

    function getClaim(string calldata claimId) external view returns (Claim memory claim, Decision memory decision) {
        bytes32 key = keccak256(bytes(claimId));
        claim = _claims[key];
        if (claim.state == State.None) revert UnknownClaim(claimId);
        decision = _decisions[key];
    }

    function stateOf(string calldata claimId) external view returns (State) {
        return _claims[keccak256(bytes(claimId))].state;
    }

    // ------------------------------------------------------------ internal

    function _pending(string calldata claimId) private view returns (bytes32 key, Claim storage claim) {
        key = keccak256(bytes(claimId));
        claim = _claims[key];
        if (claim.state == State.None) revert UnknownClaim(claimId);
        if (claim.state != State.Pending) revert AlreadyDecided(claimId, claim.state);
    }

    function _checkDamage(uint16 damageBps) private pure {
        if (damageBps > BPS && damageBps != MANUAL) revert BadClaim("damageBps");
    }

    function _dayKey(string memory fieldId, uint32 day) private pure returns (bytes32) {
        return keccak256(abi.encode(fieldId, day));
    }
}
