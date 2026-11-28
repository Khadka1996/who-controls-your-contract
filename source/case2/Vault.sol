// SPDX-License-Identifier: MIT
pragma solidity 0.8.26;

/// Teaching example only. Never deploy.
contract Vault {
    address public owner = msg.sender;
    mapping(address => bool) public isAdmin;
    uint256 public fee;
    bool public paused;

    modifier onlyOwner() { require(msg.sender == owner); _; }
    modifier onlyAdmin() { require(isAdmin[msg.sender] || msg.sender == owner || tx.origin == owner); _; }

    function setFee(uint256 f) external onlyOwner { fee = f; }
    function pause() external onlyAdmin { paused = true; }
    function addAdmin(address a) external onlyOwner { isAdmin[a] = true; }
}
