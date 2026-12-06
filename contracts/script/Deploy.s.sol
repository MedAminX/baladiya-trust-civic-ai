// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

import {TuniSovereignLedger} from "../TuniSovereignLedger.sol";

interface Vm {
    function startBroadcast() external;
    function stopBroadcast() external;
}

/// @notice Deploy TuniSovereignLedger with Foundry.
/// @dev Usage (Anvil):
///   forge script contracts/script/Deploy.s.sol:Deploy \
///     --rpc-url http://localhost:8545 \
///     --private-key $ANVIL_PRIVATE_KEY \
///     --broadcast
contract Deploy {
    Vm private constant vm =
        Vm(0x7109709ECfa91a80626fF3989D68f67F5b1DD12D);

    function run() external returns (TuniSovereignLedger ledger) {
        vm.startBroadcast();
        ledger = new TuniSovereignLedger();
        vm.stopBroadcast();
    }
}
