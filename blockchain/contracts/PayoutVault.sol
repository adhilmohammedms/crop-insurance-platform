// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {AccessControl} from "@openzeppelin/contracts/access/AccessControl.sol";
import {IERC20} from "@openzeppelin/contracts/token/ERC20/IERC20.sol";
import {SafeERC20} from "@openzeppelin/contracts/token/ERC20/utils/SafeERC20.sol";

/**
 * @title PayoutVault
 * @notice The insurer's account. It holds test rupees and pays an approved claim straight to the
 *         farmer's account.
 *
 *         Adapted from the prototype, which reserved ether and waited for the farmer to withdraw
 *         it. Here the claim contract calls pay() inside the approval transaction, so a claim is
 *         either approved and paid, or neither.
 */
contract PayoutVault is AccessControl {
    using SafeERC20 for IERC20;

    bytes32 public constant CLAIMS_ROLE = keccak256("CLAIMS_ROLE");

    IERC20 public immutable token;
    uint256 public totalPaid;
    mapping(bytes32 => uint256) public paidForClaim;

    event Paid(bytes32 indexed claimKey, address indexed farmer, uint256 amount);
    event InsurerWithdrawal(address indexed to, uint256 amount);

    error ZeroAmount();
    error AlreadyPaid(bytes32 claimKey);
    error InsurerBalanceTooLow(uint256 requested, uint256 available);

    constructor(address admin, IERC20 token_) {
        _grantRole(DEFAULT_ADMIN_ROLE, admin);
        token = token_;
    }

    function balance() public view returns (uint256) {
        return token.balanceOf(address(this));
    }

    function pay(bytes32 claimKey, address farmer, uint256 amount) external onlyRole(CLAIMS_ROLE) {
        if (amount == 0) revert ZeroAmount();
        if (paidForClaim[claimKey] != 0) revert AlreadyPaid(claimKey);
        uint256 available = balance();
        if (amount > available) revert InsurerBalanceTooLow(amount, available);
        paidForClaim[claimKey] = amount;
        totalPaid += amount;
        emit Paid(claimKey, farmer, amount);
        token.safeTransfer(farmer, amount);
    }

    function withdraw(address to, uint256 amount) external onlyRole(DEFAULT_ADMIN_ROLE) {
        uint256 available = balance();
        if (amount > available) revert InsurerBalanceTooLow(amount, available);
        emit InsurerWithdrawal(to, amount);
        token.safeTransfer(to, amount);
    }
}
