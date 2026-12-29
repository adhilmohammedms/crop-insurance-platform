// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {AccessControl} from "@openzeppelin/contracts/access/AccessControl.sol";

/**
 * @title PolicyRegistry
 * @notice The terms every claim is checked against: which field is covered, for how much,
 *         during which dates, and how much has already been paid out.
 *
 *         Adapted from the prototype. New here: the field ID, amounts in paise, and the running
 *         total of payouts, so a policy can never pay more than its sum insured.
 *
 *         No personal data. A farmer is an address; names stay in the database.
 */
contract PolicyRegistry is AccessControl {
    bytes32 public constant REGISTRAR_ROLE = keccak256("REGISTRAR_ROLE");
    bytes32 public constant CLAIMS_ROLE = keccak256("CLAIMS_ROLE");
    uint16 public constant BPS = 10_000;

    struct Policy {
        string policyId;
        string productCode;
        string fieldId;
        address farmer;        // receives the payout
        uint256 sumInsured;    // paise
        uint256 paidOut;       // paise
        uint16 triggerBps;     // guidance for the officer, never an automatic payout
        uint64 startDate;
        uint64 endDate;        // last covered second
        bool exists;
    }

    mapping(bytes32 => Policy) private _policies;
    uint256 public policyCount;

    event PolicyRegistered(
        bytes32 indexed policyKey, string policyId, string fieldId, address indexed farmer, uint256 sumInsured
    );
    event CoverageUsed(bytes32 indexed policyKey, uint256 amount, uint256 remaining);

    error PolicyExists(string policyId);
    error UnknownPolicy(string policyId);
    error BadTerms();
    error AboveRemainingCoverage(uint256 requested, uint256 remaining);

    constructor(address admin) {
        _grantRole(DEFAULT_ADMIN_ROLE, admin);
    }

    function registerPolicy(
        string calldata policyId,
        string calldata productCode,
        string calldata fieldId,
        address farmer,
        uint256 sumInsured,
        uint16 triggerBps,
        uint64 startDate,
        uint64 endDate
    ) external onlyRole(REGISTRAR_ROLE) {
        if (
            bytes(policyId).length == 0 || bytes(fieldId).length == 0 || farmer == address(0) || sumInsured == 0
                || triggerBps > BPS || endDate <= startDate
        ) revert BadTerms();
        bytes32 key = keccak256(bytes(policyId));
        if (_policies[key].exists) revert PolicyExists(policyId);

        _policies[key] = Policy({
            policyId: policyId,
            productCode: productCode,
            fieldId: fieldId,
            farmer: farmer,
            sumInsured: sumInsured,
            paidOut: 0,
            triggerBps: triggerBps,
            startDate: startDate,
            endDate: endDate,
            exists: true
        });
        policyCount++;
        emit PolicyRegistered(key, policyId, fieldId, farmer, sumInsured);
    }

    /// @notice Called by the claim contract when an approved claim is paid.
    function useCoverage(string calldata policyId, uint256 amount) external onlyRole(CLAIMS_ROLE) returns (address farmer) {
        bytes32 key = keccak256(bytes(policyId));
        Policy storage policy = _policies[key];
        if (!policy.exists) revert UnknownPolicy(policyId);
        uint256 remaining = policy.sumInsured - policy.paidOut;
        if (amount > remaining) revert AboveRemainingCoverage(amount, remaining);
        policy.paidOut += amount;
        emit CoverageUsed(key, amount, remaining - amount);
        return policy.farmer;
    }

    function getPolicy(string calldata policyId) external view returns (Policy memory) {
        Policy memory policy = _policies[keccak256(bytes(policyId))];
        if (!policy.exists) revert UnknownPolicy(policyId);
        return policy;
    }

    function exists(string calldata policyId) external view returns (bool) {
        return _policies[keccak256(bytes(policyId))].exists;
    }

    function remainingCoverage(string calldata policyId) external view returns (uint256) {
        Policy storage policy = _policies[keccak256(bytes(policyId))];
        if (!policy.exists) revert UnknownPolicy(policyId);
        return policy.sumInsured - policy.paidOut;
    }
}
