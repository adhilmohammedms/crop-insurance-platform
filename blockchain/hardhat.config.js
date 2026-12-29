require("@nomicfoundation/hardhat-toolbox");

/** @type import('hardhat/config').HardhatUserConfig */
module.exports = {
  solidity: {
    version: "0.8.24",
    settings: { optimizer: { enabled: true, runs: 200 }, viaIR: true, evmVersion: "paris" },
  },
  networks: {
    // gasPrice 0 mirrors the private chain, where transactions are free
    hardhat: { chainId: 31337, initialBaseFeePerGas: 0, gasPrice: 0 },
  },
};
