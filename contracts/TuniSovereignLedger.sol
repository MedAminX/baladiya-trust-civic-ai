// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

/// @title TuniSovereignLedger
/// @notice Anchors approved municipal settlement evidence for Baladiya-Trust.
/// @dev The contract stores only commitment hashes, opaque references, a public
///      project code, an integer amount in millimes and a timestamp. It must
///      never receive citizen names, addresses, contact details, identity
///      documents or private inspection evidence.
///
///      The `commitmentHash` is a salted SHA-256 commitment produced off-chain.
///      It is **not** a zero-knowledge proof. See docs/BLOCKCHAIN_PRIVACY.md.
contract TuniSovereignLedger {
    /// @notice A single approved settlement anchored on-chain.
    struct Settlement {
        bytes32 commitmentHash;
        bytes32 settlementReference;
        bytes32 approvalReference;
        string projectReference;
        uint256 amountMillimes;
        uint256 recordedAt;
        address recordedBy;
    }

    /// @notice Maximum accepted UTF-8 length of a public project reference.
    uint256 public constant MAX_PROJECT_REFERENCE_LENGTH = 64;

    /// @notice Contract owner; manages the settler allow-list.
    address public owner;

    /// @notice Addresses allowed to record settlements (backend/agent signer).
    mapping(address => bool) public isSettler;

    /// @notice Commitment hash -> settlement record.
    mapping(bytes32 => Settlement) private _settlements;

    /// @notice Commitment hashes already anchored (duplicate protection).
    mapping(bytes32 => bool) public settledCommitments;

    /// @notice Settlement references already anchored (duplicate protection).
    mapping(bytes32 => bool) public settledReferences;

    /// @notice Ordered list of anchored commitment hashes.
    bytes32[] private _settlementKeys;

    /// @notice Number of settlements anchored.
    uint256 public settlementCount;

    event SettlementRecorded(
        bytes32 indexed commitmentHash,
        bytes32 indexed settlementReference,
        bytes32 indexed approvalReference,
        string projectReference,
        uint256 amountMillimes,
        address recordedBy,
        uint256 recordedAt
    );

    event SettlerUpdated(address indexed settler, bool authorized);
    event OwnershipTransferred(address indexed previousOwner, address indexed newOwner);

    error Unauthorized();
    error InvalidAddress();
    error InvalidCommitment();
    error InvalidSettlementReference();
    error InvalidApprovalReference();
    error InvalidProjectReference();
    error InvalidAmount();
    error DuplicateCommitment();
    error DuplicateSettlement();
    error SettlementNotFound();

    modifier onlyOwner() {
        if (msg.sender != owner) revert Unauthorized();
        _;
    }

    modifier onlySettler() {
        if (!isSettler[msg.sender]) revert Unauthorized();
        _;
    }

    constructor() {
        owner = msg.sender;
        isSettler[msg.sender] = true;
        emit OwnershipTransferred(address(0), msg.sender);
        emit SettlerUpdated(msg.sender, true);
    }

    /// @notice Authorize or revoke a settlement submitter.
    /// @dev Only the owner can call this. The zero address is rejected.
    function setSettler(address settler, bool authorized) external onlyOwner {
        if (settler == address(0)) revert InvalidAddress();
        // forge-lint: disable-next-line(missing-events-access-control)
        isSettler[settler] = authorized;
        emit SettlerUpdated(settler, authorized);
    }

    /// @notice Transfer ownership of the allow-list manager.
    function transferOwnership(address newOwner) external onlyOwner {
        if (newOwner == address(0)) revert InvalidAddress();
        address previous = owner;
        owner = newOwner;
        // The previous owner keeps no residual settlement rights; the new owner
        // must be explicitly authorized before it can record settlements.
        if (isSettler[previous]) {
            isSettler[previous] = false;
            emit SettlerUpdated(previous, false);
        }
        emit OwnershipTransferred(previous, newOwner);
    }

    /// @notice Anchor one approved settlement tranche.
    /// @param commitmentHash Salted SHA-256 commitment of the off-chain payload.
    /// @param settlementReference Unique opaque settlement/tranche reference.
    /// @param approvalReference Hash/reference of the human approval record.
    /// @param projectReference Public project code (never citizen data).
    /// @param amountMillimes Approved amount in integer millimes (1 TND = 1000).
    function recordSettlement(
        bytes32 commitmentHash,
        bytes32 settlementReference,
        bytes32 approvalReference,
        string calldata projectReference,
        uint256 amountMillimes
    ) external onlySettler {
        if (commitmentHash == bytes32(0)) revert InvalidCommitment();
        if (settlementReference == bytes32(0)) revert InvalidSettlementReference();
        if (approvalReference == bytes32(0)) revert InvalidApprovalReference();

        uint256 projectLength = bytes(projectReference).length;
        if (projectLength == 0 || projectLength > MAX_PROJECT_REFERENCE_LENGTH) {
            revert InvalidProjectReference();
        }
        if (amountMillimes == 0) revert InvalidAmount();
        if (settledCommitments[commitmentHash]) revert DuplicateCommitment();
        if (settledReferences[settlementReference]) revert DuplicateSettlement();

        uint256 timestamp = block.timestamp;
        _settlements[commitmentHash] = Settlement({
            commitmentHash: commitmentHash,
            settlementReference: settlementReference,
            approvalReference: approvalReference,
            projectReference: projectReference,
            amountMillimes: amountMillimes,
            recordedAt: timestamp,
            recordedBy: msg.sender
        });
        settledCommitments[commitmentHash] = true;
        settledReferences[settlementReference] = true;
        _settlementKeys.push(commitmentHash);
        settlementCount += 1;

        emit SettlementRecorded(
            commitmentHash,
            settlementReference,
            approvalReference,
            projectReference,
            amountMillimes,
            msg.sender,
            timestamp
        );
    }

    /// @notice Read one anchored settlement.
    function getSettlement(bytes32 commitmentHash)
        external
        view
        returns (Settlement memory)
    {
        if (!settledCommitments[commitmentHash]) revert SettlementNotFound();
        return _settlements[commitmentHash];
    }

    /// @notice True when the commitment is already anchored.
    function isSettled(bytes32 commitmentHash) external view returns (bool) {
        return settledCommitments[commitmentHash];
    }

    /// @notice Commitment hash at an ordered index (0-based).
    function settlementKeyAt(uint256 index) external view returns (bytes32) {
        return _settlementKeys[index];
    }
}
