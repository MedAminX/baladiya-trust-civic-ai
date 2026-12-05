# Baladiya-Trust (Track 4) — UML Class Diagram & Data Model Specification

## 1. UML Class Diagram (Mermaid)

```mermaid
classDiagram
    class Governorate {
        +int id
        +string code
        +string name
        +string name_ar
        +string region
        +float latitude
        +float longitude
    }

    class Municipality {
        +int id
        +string code
        +string name
        +int population
        +float latitude
        +float longitude
        +bool location_is_simulated
    }

    class StakeholderUser {
        +int id
        +string username
        +string email
        +Role role
        +string governorate
        +string wallet_address
        +string preferred_dialect
        +string residency_commitment_hash
    }

    class MunicipalBudget {
        +int id
        +int fiscal_year
        +Decimal total_envelope_tnd
        +Decimal participatory_pool_tnd
        +Decimal allocated_tnd
        +Decimal disbursed_tnd
        +Status status
    }

    class ProposalCluster {
        +int id
        +string cluster_code
        +string title
        +WorkCategory category
        +float similarity_threshold
        +Status status
    }

    class PublicWorkProposal {
        +int id
        +string proposal_code
        +string title
        +text description
        +Language language
        +WorkCategory category
        +string zone_name
        +float similarity_score
        +Status status
    }

    class CostEstimate {
        +int id
        +string estimate_code
        +Decimal materials_subtotal_tnd
        +Decimal labor_cost_tnd
        +Decimal other_justified_costs_tnd
        +Decimal contingency_pct
        +Decimal total_estimated_tnd
    }

    class CostEstimateLine {
        +int id
        +int line_number
        +string item_description
        +string unit
        +Decimal quantity
        +Decimal unit_price_tnd
        +Decimal line_total_tnd
    }

    class FundingRound {
        +int id
        +string round_code
        +string title
        +Decimal matching_pool_tnd
        +Decimal max_contribution_per_voter_tnd
        +datetime starts_at
        +datetime ends_at
        +Status status
    }

    class QuadraticVote {
        +int id
        +Decimal contribution_tnd
        +Decimal vote_weight
        +string voter_eligibility_commitment
        +bool is_valid
    }

    class FundingAllocation {
        +int id
        +int unique_voters_count
        +Decimal direct_contributions_tnd
        +Decimal quadratic_match_tnd
        +Decimal total_allocated_tnd
        +int rank
        +bool is_selected
    }

    class PublicWorkProject {
        +int id
        +string project_code
        +string title
        +Decimal approved_budget_tnd
        +Decimal total_disbursed_tnd
        +float overall_progress_pct
        +Status status
    }

    class ProjectMilestone {
        +int id
        +int sequence_number
        +string title
        +float target_progress_pct
        +float actual_progress_pct
        +Decimal planned_budget_tnd
        +Status status
    }

    class InspectionEvent {
        +int id
        +string event_id
        +datetime timestamp
        +float reported_progress_pct
        +float expected_progress_pct
        +Decimal disbursed_amount
        +Decimal completed_work_value
        +bool location_is_simulated
    }

    class AnomalyAndForecastEvent {
        +int id
        +bool is_anomaly
        +float anomaly_score
        +Severity severity
        +json reasons
        +string model_version
    }

    class AgentLoopExecution {
        +int id
        +string thread_id
        +Status status
        +string current_step
        +bool approval_required
        +float confidence_score
    }

    class HumanApproval {
        +int id
        +string approval_code
        +ActionType action_type
        +Decimal requested_amount_tnd
        +Status status
    }

    class SettlementTranche {
        +int id
        +string tranche_code
        +int tranche_number
        +Decimal amount_tnd
        +Status status
    }

    class OnChainZKReceipt {
        +int id
        +string commitment_hash
        +string transaction_hash
        +int chain_id
        +string contract_address
        +int block_number
        +Status status
        +string project_reference
    }

    Governorate "1" --> "*" Municipality : contains
    Municipality "1" --> "*" StakeholderUser : hosts
    Municipality "1" --> "*" MunicipalBudget : owns
    Municipality "1" --> "*" ProposalCluster : groups
    Municipality "1" --> "*" PublicWorkProposal : receives
    StakeholderUser "1" --> "*" PublicWorkProposal : submits (private)
    ProposalCluster "1" --> "*" PublicWorkProposal : clusters
    PublicWorkProposal "1" --> "*" CostEstimate : estimated by
    CostEstimate "1" *-- "*" CostEstimateLine : composed of
    MunicipalBudget "1" --> "*" FundingRound : funds
    FundingRound "1" --> "*" QuadraticVote : collects
    PublicWorkProposal "1" --> "*" QuadraticVote : receives
    StakeholderUser "1" --> "*" QuadraticVote : casts (private)
    FundingRound "1" --> "*" FundingAllocation : distributes
    PublicWorkProposal "1" --> "*" FundingAllocation : awarded
    PublicWorkProposal "1" --> "0..1" PublicWorkProject : becomes
    PublicWorkProject "1" *-- "*" ProjectMilestone : tracked by
    PublicWorkProject "1" --> "*" InspectionEvent : inspected via
    ProjectMilestone "1" --> "*" InspectionEvent : evaluated in
    InspectionEvent "1" --> "0..1" AnomalyAndForecastEvent : analyzed by
    PublicWorkProposal "1" --> "*" AgentLoopExecution : orchestrated by
    PublicWorkProject "1" --> "*" SettlementTranche : disbursed via
    SettlementTranche "1" --> "0..1" HumanApproval : gated by
    SettlementTranche "1" --> "0..1" OnChainZKReceipt : verified by
```

## 2. Privacy & Security Design Rules
- **PII Segregation:** `PublicWorkProposal.submitted_by` and `QuadraticVote.voter` are stored as foreign keys in PostgreSQL for ownership and uniqueness enforcement, but are **never** exposed in public serializers or sent to the smart contract.
- **Soulbound Residency Commitment:** Citizens are represented on-chain and in public vote ledgers solely via `residency_commitment_hash` (`0x...`), a salted SHA-256 commitment.
