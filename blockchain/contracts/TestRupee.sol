// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {ERC20} from "@openzeppelin/contracts/token/ERC20/ERC20.sol";
import {AccessControl} from "@openzeppelin/contracts/access/AccessControl.sol";

/**
 * @title TestRupee
 * @notice Play money for the demo. One token is one test rupee and it has two
 *         decimals, so the smallest unit is one paisa. It has no real value.
 */
contract TestRupee is ERC20, AccessControl {
    constructor(address admin) ERC20("Test Rupee (no real value)", "tINR") {
        _grantRole(DEFAULT_ADMIN_ROLE, admin);
    }

    function decimals() public pure override returns (uint8) {
        return 2;
    }

    function mint(address to, uint256 amount) external onlyRole(DEFAULT_ADMIN_ROLE) {
        _mint(to, amount);
    }
}
