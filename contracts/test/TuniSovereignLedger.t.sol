// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

import {TuniSovereignLedger} from "../TuniSovereignLedger.sol";

interface Vm {
    function prank(address sender) external;
    function startPrank(address sender) external;
    function stopPrank() external;
    function expectRevert(bytes4 revertData) external;
    function expectEmit(
        bool checkTopic1,
        bool checkTopic2,
        bool checkTopic3,
        bool checkData,
        address emitter
    ) external;
    function warp(uint256 timestamp) external;
}

/// @dev Self-contained Foundry tests (no forge-std dependency).
contract TuniSovereignLedgerTest {
    Vm private constant vm =
        Vm(0x7109709ECfa91a80626fF3989D68f67F5b1DD12D);

    TuniSovereignLedger private ledger;

    event SettlementRecorded(
        bytes32 indexed commitmentHash,
        bytes32 indexed settlementReference,
        bytes32 indexed approvalReference,
        string projectReference,
        uint256 amountMillimes,
        address recordedBy,
        uint256 recordedAt
    );

    address private constant SETTLER = address(0xBEEF);
    address private constant OUTSIDER = address(0xCAFE);
    address private constant NEW_OWNER = address(0x1234);

    bytes32 private constant COMMITMENT = keccak256("commitment-1");
    bytes32 private constant COMMITMENT_2 = keccak256("commitment-2");
    bytes32 private constant SETTLEMENT_REF = keccak256("settlement-1");
    bytes32 private constant SETTLEMENT_REF_2 = keccak256("settlement-2");
    bytes32 private constant APPROVAL_REF = keccak256("approval-1");
    bytes32 private constant APPROVAL_REF_2 = keccak256("approval-2");
    string private constant PROJECT_REF = "PROJECT-00012";
    string private constant PROJECT_REF_2 = "PROJECT-00013";
    uint256 private constant AMOUNT_MILLIMES = 1_220_025;
    uint256 private constant AMOUNT_MILLIMES_2 = 345_556;

    function setUp() public {
        ledger = new TuniSovereignLedger();
        ledger.setSettler(SETTLER, true);
    }

    // ------------------------------------------------------------ helpers

    function assertTrue(bool condition, string memory message) internal pure {
        require(condition, message);
    }

    function assertEq(bytes32 left, bytes32 right) internal pure {
        require(left == right, "bytes32 mismatch");
    }

    function assertEq(uint256 left, uint256 right) internal pure {
        require(left == right, "uint256 mismatch");
    }

    function assertEq(address left, address right) internal pure {
        require(left == right, "address mismatch");
    }

    function assertEq(string memory left, string memory right) internal pure {
        require(
            keccak256(bytes(left)) == keccak256(bytes(right)),
            "string mismatch"
        );
    }

    function _recordDefault() internal {
        vm.prank(SETTLER);
        ledger.recordSettlement(
            COMMITMENT,
            SETTLEMENT_REF,
            APPROVAL_REF,
            PROJECT_REF,
            AMOUNT_MILLIMES
        );
    }

    // ------------------------------------------------------ access control

    function testOwnerIsInitialSettler() public view {
        assertEq(ledger.owner(), address(this));
        assertTrue(ledger.isSettler(address(this)), "owner must be settler");
    }

    function testOwnerCanAuthorizeAndRevokeSettler() public {
        assertTrue(ledger.isSettler(SETTLER), "settler must be authorized");
        ledger.setSettler(SETTLER, false);
        assertTrue(!ledger.isSettler(SETTLER), "settler must be revoked");
        ledger.setSettler(SETTLER, true);
        assertTrue(ledger.isSettler(SETTLER), "settler must be re-authorized");
    }

    function testNonOwnerCannotAuthorizeSettler() public {
        vm.startPrank(OUTSIDER);
        vm.expectRevert(TuniSovereignLedger.Unauthorized.selector);
        ledger.setSettler(OUTSIDER, true);
        vm.stopPrank();
    }

    function testZeroAddressSettlerRejected() public {
        vm.expectRevert(TuniSovereignLedger.InvalidAddress.selector);
        ledger.setSettler(address(0), true);
    }

    function testRevokedSettlerCannotRecord() public {
        ledger.setSettler(SETTLER, false);
        vm.startPrank(SETTLER);
        vm.expectRevert(TuniSovereignLedger.Unauthorized.selector);
        ledger.recordSettlement(
            COMMITMENT,
            SETTLEMENT_REF,
            APPROVAL_REF,
            PROJECT_REF,
            AMOUNT_MILLIMES
        );
        vm.stopPrank();
    }

    function testTransferOwnership() public {
        ledger.transferOwnership(NEW_OWNER);
        assertEq(ledger.owner(), NEW_OWNER);
        assertTrue(
            !ledger.isSettler(address(this)),
            "previous owner must lose settler rights"
        );

        vm.startPrank(address(this));
        vm.expectRevert(TuniSovereignLedger.Unauthorized.selector);
        ledger.setSettler(OUTSIDER, true);
        vm.stopPrank();

        vm.prank(NEW_OWNER);
        ledger.setSettler(NEW_OWNER, true);
        assertTrue(ledger.isSettler(NEW_OWNER), "new owner must be settler");
    }

    function testTransferOwnershipRejectsZeroAddress() public {
        vm.expectRevert(TuniSovereignLedger.InvalidAddress.selector);
        ledger.transferOwnership(address(0));
    }

    // ---------------------------------------------------------- settlement

    function testAuthorizedSettlementStoresRecordAndCount() public {
        _recordDefault();

        TuniSovereignLedger.Settlement memory settlement =
            ledger.getSettlement(COMMITMENT);
        assertEq(settlement.commitmentHash, COMMITMENT);
        assertEq(settlement.settlementReference, SETTLEMENT_REF);
        assertEq(settlement.approvalReference, APPROVAL_REF);
        assertEq(settlement.projectReference, PROJECT_REF);
        assertEq(settlement.amountMillimes, AMOUNT_MILLIMES);
        assertEq(settlement.recordedBy, SETTLER);
        assertTrue(settlement.recordedAt > 0, "timestamp must be set");
        assertTrue(ledger.isSettled(COMMITMENT), "commitment must be settled");
        assertEq(ledger.settlementCount(), 1);
    }

    function testSettlementEmitsEvent() public {
        vm.warp(1_700_000_000);
        vm.expectEmit(true, true, true, true, address(ledger));
        emit SettlementRecorded(
            COMMITMENT,
            SETTLEMENT_REF,
            APPROVAL_REF,
            PROJECT_REF,
            AMOUNT_MILLIMES,
            SETTLER,
            1_700_000_000
        );
        _recordDefault();
    }

    function testUnauthorizedSettlementRejected() public {
        vm.startPrank(OUTSIDER);
        vm.expectRevert(TuniSovereignLedger.Unauthorized.selector);
        ledger.recordSettlement(
            COMMITMENT,
            SETTLEMENT_REF,
            APPROVAL_REF,
            PROJECT_REF,
            AMOUNT_MILLIMES
        );
        vm.stopPrank();
    }

    function testDuplicateCommitmentRejected() public {
        _recordDefault();
        vm.startPrank(SETTLER);
        vm.expectRevert(TuniSovereignLedger.DuplicateCommitment.selector);
        ledger.recordSettlement(
            COMMITMENT,
            SETTLEMENT_REF_2,
            APPROVAL_REF_2,
            PROJECT_REF_2,
            AMOUNT_MILLIMES_2
        );
        vm.stopPrank();
    }

    function testDuplicateSettlementReferenceRejected() public {
        _recordDefault();
        vm.startPrank(SETTLER);
        vm.expectRevert(TuniSovereignLedger.DuplicateSettlement.selector);
        ledger.recordSettlement(
            COMMITMENT_2,
            SETTLEMENT_REF,
            APPROVAL_REF_2,
            PROJECT_REF_2,
            AMOUNT_MILLIMES_2
        );
        vm.stopPrank();
    }

    function testZeroCommitmentRejected() public {
        vm.startPrank(SETTLER);
        vm.expectRevert(TuniSovereignLedger.InvalidCommitment.selector);
        ledger.recordSettlement(
            bytes32(0),
            SETTLEMENT_REF,
            APPROVAL_REF,
            PROJECT_REF,
            AMOUNT_MILLIMES
        );
        vm.stopPrank();
    }

    function testZeroSettlementReferenceRejected() public {
        vm.startPrank(SETTLER);
        vm.expectRevert(TuniSovereignLedger.InvalidSettlementReference.selector);
        ledger.recordSettlement(
            COMMITMENT,
            bytes32(0),
            APPROVAL_REF,
            PROJECT_REF,
            AMOUNT_MILLIMES
        );
        vm.stopPrank();
    }

    function testZeroApprovalReferenceRejected() public {
        vm.startPrank(SETTLER);
        vm.expectRevert(TuniSovereignLedger.InvalidApprovalReference.selector);
        ledger.recordSettlement(
            COMMITMENT,
            SETTLEMENT_REF,
            bytes32(0),
            PROJECT_REF,
            AMOUNT_MILLIMES
        );
        vm.stopPrank();
    }

    function testEmptyProjectReferenceRejected() public {
        vm.startPrank(SETTLER);
        vm.expectRevert(TuniSovereignLedger.InvalidProjectReference.selector);
        ledger.recordSettlement(
            COMMITMENT,
            SETTLEMENT_REF,
            APPROVAL_REF,
            "",
            AMOUNT_MILLIMES
        );
        vm.stopPrank();
    }

    function testOverlongProjectReferenceRejected() public {
        bytes memory longBytes = new bytes(65);
        for (uint256 index = 0; index < longBytes.length; index++) {
            longBytes[index] = "A";
        }
        vm.startPrank(SETTLER);
        vm.expectRevert(TuniSovereignLedger.InvalidProjectReference.selector);
        ledger.recordSettlement(
            COMMITMENT,
            SETTLEMENT_REF,
            APPROVAL_REF,
            string(longBytes),
            AMOUNT_MILLIMES
        );
        vm.stopPrank();
    }

    function testZeroAmountRejected() public {
        vm.startPrank(SETTLER);
        vm.expectRevert(TuniSovereignLedger.InvalidAmount.selector);
        ledger.recordSettlement(
            COMMITMENT,
            SETTLEMENT_REF,
            APPROVAL_REF,
            PROJECT_REF,
            0
        );
        vm.stopPrank();
    }

    function testUnknownSettlementLookupRejected() public {
        vm.expectRevert(TuniSovereignLedger.SettlementNotFound.selector);
        ledger.getSettlement(COMMITMENT);
    }

    function testSettlementKeyAt() public {
        _recordDefault();
        vm.prank(SETTLER);
        ledger.recordSettlement(
            COMMITMENT_2,
            SETTLEMENT_REF_2,
            APPROVAL_REF_2,
            PROJECT_REF_2,
            AMOUNT_MILLIMES_2
        );
        assertEq(ledger.settlementKeyAt(0), COMMITMENT);
        assertEq(ledger.settlementKeyAt(1), COMMITMENT_2);
        assertEq(ledger.settlementCount(), 2);
    }

    function testDifferentTranchesOfSameProjectAreAllowed() public {
        _recordDefault();
        vm.prank(SETTLER);
        ledger.recordSettlement(
            COMMITMENT_2,
            SETTLEMENT_REF_2,
            APPROVAL_REF_2,
            PROJECT_REF,
            AMOUNT_MILLIMES_2
        );
        assertEq(ledger.settlementCount(), 2);
    }
}
