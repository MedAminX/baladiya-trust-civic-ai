from decimal import Decimal
import uuid
from django.contrib.auth.password_validation import validate_password
from rest_framework import serializers
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer

from .models import (
    AgentLoopExecution,
    AnomalyAndForecastEvent,
    CostEstimate,
    CostEstimateLine,
    FundingAllocation,
    FundingRound,
    Governorate,
    HumanApproval,
    InspectionEvent,
    MunicipalBudget,
    Municipality,
    OnChainZKReceipt,
    ProjectMilestone,
    ProposalCluster,
    PublicWorkProject,
    PublicWorkProposal,
    QuadraticVote,
    SettlementTranche,
    StakeholderUser,
)
from .services import compute_residency_commitment


# ============================================================================
# 1. Authentication & User Serializers
# ============================================================================
class SovereignTokenObtainPairSerializer(TokenObtainPairSerializer):
    @classmethod
    def get_token(cls, user: StakeholderUser):
        token = super().get_token(user)
        token["role"] = user.role
        token["governorate"] = user.governorate
        token["municipality_id"] = user.municipality_id
        token["wallet_address"] = user.wallet_address or ""
        token["preferred_dialect"] = user.preferred_dialect
        return token


class UserRegistrationSerializer(serializers.ModelSerializer):
    password = serializers.CharField(write_only=True, min_length=8)
    # Self-registration defaults to COOP_MEMBER; privileged roles cannot be self-assigned anonymously
    role = serializers.ChoiceField(
        choices=[
            (StakeholderUser.Role.COOP_MEMBER, "Farmer / Citizen / Field Operator"),
            (StakeholderUser.Role.REGIONAL_AUDITOR, "Regional GDA / PCT / Municipal Auditor"),
        ],
        default=StakeholderUser.Role.COOP_MEMBER,
        required=False,
    )

    class Meta:
        model = StakeholderUser
        fields = [
            "id",
            "username",
            "email",
            "password",
            "first_name",
            "last_name",
            "role",
            "governorate",
            "municipality",
            "wallet_address",
            "preferred_dialect",
        ]

    def validate_password(self, value):
        validate_password(value)
        return value

    def create(self, validated_data):
        password = validated_data.pop("password")
        user = StakeholderUser(**validated_data)
        user.set_password(password)
        user.save()
        muni_code = user.municipality.code if user.municipality else user.governorate
        user.residency_commitment_hash = compute_residency_commitment(
            user.id, muni_code, uuid.uuid4().hex
        )
        user.save(update_fields=["residency_commitment_hash"])
        return user


class UserProfileSerializer(serializers.ModelSerializer):
    class Meta:
        model = StakeholderUser
        fields = [
            "id",
            "username",
            "email",
            "first_name",
            "last_name",
            "role",
            "governorate",
            "municipality",
            "wallet_address",
            "preferred_dialect",
            "residency_commitment_hash",
            "date_joined",
        ]
        read_only_fields = ["id", "username", "role", "residency_commitment_hash", "date_joined"]


# ============================================================================
# 2. Geography & Municipal Budget Serializers
# ============================================================================
class GovernorateSerializer(serializers.ModelSerializer):
    class Meta:
        model = Governorate
        fields = "__all__"


class MunicipalitySerializer(serializers.ModelSerializer):
    governorate_name = serializers.CharField(source="governorate.name", read_only=True)

    class Meta:
        model = Municipality
        fields = [
            "id",
            "governorate",
            "governorate_name",
            "code",
            "name",
            "population",
            "latitude",
            "longitude",
            "location_is_simulated",
            "created_at",
        ]


class MunicipalBudgetSerializer(serializers.ModelSerializer):
    municipality_name = serializers.CharField(source="municipality.name", read_only=True)

    class Meta:
        model = MunicipalBudget
        fields = [
            "id",
            "municipality",
            "municipality_name",
            "fiscal_year",
            "total_envelope_tnd",
            "participatory_pool_tnd",
            "allocated_tnd",
            "disbursed_tnd",
            "status",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["allocated_tnd", "disbursed_tnd", "created_at", "updated_at"]

    def validate(self, attrs):
        total = attrs.get("total_envelope_tnd", getattr(self.instance, "total_envelope_tnd", Decimal("0")))
        pool = attrs.get("participatory_pool_tnd", getattr(self.instance, "participatory_pool_tnd", Decimal("0")))
        if pool > total:
            raise serializers.ValidationError(
                {"participatory_pool_tnd": "Participatory pool cannot exceed total budget envelope."}
            )
        return attrs


# ============================================================================
# 3. Citizen Proposals & Clusters (Strict PII Protection)
# ============================================================================
class ProposalClusterSerializer(serializers.ModelSerializer):
    proposals_count = serializers.IntegerField(source="proposals.count", read_only=True)

    class Meta:
        model = ProposalCluster
        fields = [
            "id",
            "municipality",
            "cluster_code",
            "title",
            "category",
            "summary",
            "similarity_threshold",
            "status",
            "proposals_count",
            "created_at",
        ]


class PublicWorkProposalSerializer(serializers.ModelSerializer):
    """
    Protects citizen privacy: submitted_by user ID/name/email are NEVER serialized publicly.
    """
    municipality_name = serializers.CharField(source="municipality.name", read_only=True)

    class Meta:
        model = PublicWorkProposal
        fields = [
            "id",
            "proposal_code",
            "municipality",
            "municipality_name",
            "cluster",
            "title",
            "description",
            "language",
            "category",
            "zone_name",
            "latitude",
            "longitude",
            "location_is_simulated",
            "evidence_reference",
            "similarity_score",
            "status",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["proposal_code", "created_at", "updated_at"]


# ============================================================================
# 4. Deterministic Cost Estimates & Estimate Lines
# ============================================================================
class CostEstimateLineSerializer(serializers.ModelSerializer):
    class Meta:
        model = CostEstimateLine
        fields = [
            "id",
            "cost_estimate",
            "line_number",
            "item_description",
            "unit",
            "quantity",
            "unit_price_tnd",
            "line_total_tnd",
            "price_source_ref",
        ]
        read_only_fields = ["line_total_tnd"]


class CostEstimateSerializer(serializers.ModelSerializer):
    lines = CostEstimateLineSerializer(many=True, read_only=True)

    class Meta:
        model = CostEstimate
        fields = [
            "id",
            "proposal",
            "estimate_code",
            "methodology_reference",
            "materials_subtotal_tnd",
            "labor_cost_tnd",
            "other_justified_costs_tnd",
            "contingency_pct",
            "total_estimated_tnd",
            "is_active",
            "computed_by",
            "lines",
            "created_at",
        ]
        read_only_fields = [
            "estimate_code",
            "materials_subtotal_tnd",
            "total_estimated_tnd",
            "created_at",
        ]


# ============================================================================
# 5. Quadratic Funding Rounds, Privacy-Preserving Votes & Allocations
# ============================================================================
class FundingRoundSerializer(serializers.ModelSerializer):
    municipality_name = serializers.CharField(source="municipality.name", read_only=True)

    class Meta:
        model = FundingRound
        fields = [
            "id",
            "municipality",
            "municipality_name",
            "budget",
            "round_code",
            "title",
            "matching_pool_tnd",
            "max_contribution_per_voter_tnd",
            "starts_at",
            "ends_at",
            "status",
            "created_at",
        ]

    def validate(self, attrs):
        starts_at = attrs.get("starts_at", getattr(self.instance, "starts_at", None))
        ends_at = attrs.get("ends_at", getattr(self.instance, "ends_at", None))
        if starts_at and ends_at and ends_at <= starts_at:
            raise serializers.ValidationError({"ends_at": "End timestamp must be after start timestamp."})
        return attrs


class QuadraticVoteSerializer(serializers.ModelSerializer):
    """
    Never exposes voter user ID or identity; only anonymous soulbound commitment hash.
    """
    class Meta:
        model = QuadraticVote
        fields = [
            "id",
            "funding_round",
            "proposal",
            "contribution_tnd",
            "vote_weight",
            "voter_eligibility_commitment",
            "is_valid",
            "created_at",
        ]
        read_only_fields = ["vote_weight", "is_valid", "created_at"]
        extra_kwargs = {
            "voter_eligibility_commitment": {"required": False, "allow_blank": True},
        }


class FundingAllocationSerializer(serializers.ModelSerializer):
    proposal_code = serializers.CharField(source="proposal.proposal_code", read_only=True)
    proposal_title = serializers.CharField(source="proposal.title", read_only=True)

    class Meta:
        model = FundingAllocation
        fields = [
            "id",
            "funding_round",
            "proposal",
            "proposal_code",
            "proposal_title",
            "unique_voters_count",
            "direct_contributions_tnd",
            "quadratic_match_tnd",
            "total_allocated_tnd",
            "matching_share_pct",
            "rank",
            "is_selected",
            "computed_at",
        ]


# ============================================================================
# 6. Public-Work Projects, Milestones & Shared Contract Serializers (5.1 - 5.4)
# ============================================================================
class ProjectMilestoneSerializer(serializers.ModelSerializer):
    class Meta:
        model = ProjectMilestone
        fields = [
            "id",
            "project",
            "sequence_number",
            "title",
            "description",
            "target_progress_pct",
            "actual_progress_pct",
            "planned_budget_tnd",
            "due_date",
            "status",
            "completed_at",
        ]


class PublicWorkProjectSerializer(serializers.ModelSerializer):
    milestones = ProjectMilestoneSerializer(many=True, read_only=True)
    municipality_name = serializers.CharField(source="municipality.name", read_only=True)

    class Meta:
        model = PublicWorkProject
        fields = [
            "id",
            "project_code",
            "proposal",
            "municipality",
            "municipality_name",
            "funding_allocation",
            "project_manager",
            "title",
            "approved_budget_tnd",
            "total_disbursed_tnd",
            "overall_progress_pct",
            "start_date",
            "expected_end_date",
            "latitude",
            "longitude",
            "location_is_simulated",
            "status",
            "milestones",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["project_code", "created_at", "updated_at"]


class InspectionEventSerializer(serializers.ModelSerializer):
    """
    Shared Integration Contract 5.1:
    event_id, project_id, milestone_id, municipality_id, timestamp,
    reported_progress_pct, expected_progress_pct, disbursed_amount,
    completed_work_value, latitude, longitude, location_is_simulated, evidence_reference
    """
    project_id = serializers.PrimaryKeyRelatedField(
        source="project", queryset=PublicWorkProject.objects.all()
    )
    milestone_id = serializers.PrimaryKeyRelatedField(
        source="milestone", queryset=ProjectMilestone.objects.all(), required=False, allow_null=True
    )
    municipality_id = serializers.PrimaryKeyRelatedField(
        source="municipality", queryset=Municipality.objects.all()
    )
    disbursed_amount = serializers.DecimalField(
        max_digits=14, decimal_places=3, coerce_to_string=False
    )
    completed_work_value = serializers.DecimalField(
        max_digits=14, decimal_places=3, coerce_to_string=False
    )

    class Meta:
        model = InspectionEvent
        fields = [
            "id",
            "event_id",
            "project_id",
            "milestone_id",
            "municipality_id",
            "timestamp",
            "reported_progress_pct",
            "expected_progress_pct",
            "disbursed_amount",
            "completed_work_value",
            "latitude",
            "longitude",
            "location_is_simulated",
            "evidence_reference",
            "ingestion_protocol",
            "created_at",
        ]
        read_only_fields = ["id", "created_at"]


class AnomalyAndForecastEventSerializer(serializers.ModelSerializer):
    """
    Shared Integration Contract 5.2:
    event_id, is_anomaly, anomaly_score, severity, reasons, model_version
    """
    event_id = serializers.SlugRelatedField(
        source="inspection_event",
        slug_field="event_id",
        queryset=InspectionEvent.objects.all(),
        required=False,
        allow_null=True,
    )

    class Meta:
        model = AnomalyAndForecastEvent
        fields = [
            "id",
            "event_id",
            "project",
            "is_anomaly",
            "anomaly_score",
            "severity",
            "reasons",
            "model_version",
            "forecasted_delay_days",
            "detected_at",
        ]
        read_only_fields = ["id", "detected_at"]


class AgentLoopExecutionSerializer(serializers.ModelSerializer):
    """
    Shared Integration Contract 5.3:
    thread_id, proposal_id, status, current_step, cost_estimate_id,
    funding_allocation_id, anomaly_event_id, approval_required, explanation
    """
    proposal_id = serializers.PrimaryKeyRelatedField(
        source="proposal", queryset=PublicWorkProposal.objects.all(), required=False, allow_null=True
    )
    cost_estimate_id = serializers.PrimaryKeyRelatedField(
        source="cost_estimate", queryset=CostEstimate.objects.all(), required=False, allow_null=True
    )
    funding_allocation_id = serializers.PrimaryKeyRelatedField(
        source="funding_allocation",
        queryset=FundingAllocation.objects.all(),
        required=False,
        allow_null=True,
    )
    anomaly_event_id = serializers.PrimaryKeyRelatedField(
        source="anomaly_event",
        queryset=AnomalyAndForecastEvent.objects.all(),
        required=False,
        allow_null=True,
    )

    class Meta:
        model = AgentLoopExecution
        fields = [
            "id",
            "thread_id",
            "proposal_id",
            "project",
            "status",
            "current_step",
            "cost_estimate_id",
            "funding_allocation_id",
            "anomaly_event_id",
            "approval_required",
            "explanation",
            "trigger_source",
            "darja_transcript",
            "parsed_intent_json",
            "mcp_tools_invoked",
            "skills_executed",
            "confidence_score",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]


class HumanApprovalSerializer(serializers.ModelSerializer):
    class Meta:
        model = HumanApproval
        fields = [
            "id",
            "approval_code",
            "action_type",
            "proposal",
            "project",
            "settlement_tranche",
            "agent_execution",
            "requested_amount_tnd",
            "reason",
            "status",
            "requested_by",
            "reviewed_by",
            "reviewer_notes",
            "requested_at",
            "reviewed_at",
        ]
        read_only_fields = [
            "approval_code",
            "status",
            "requested_by",
            "reviewed_by",
            "reviewed_at",
            "requested_at",
        ]


class SettlementTrancheSerializer(serializers.ModelSerializer):
    class Meta:
        model = SettlementTranche
        fields = [
            "id",
            "tranche_code",
            "project",
            "milestone",
            "tranche_number",
            "amount_tnd",
            "status",
            "created_at",
            "settled_at",
        ]
        read_only_fields = ["tranche_code", "status", "created_at", "settled_at"]


class OnChainZKReceiptSerializer(serializers.ModelSerializer):
    """
    Shared Integration Contract 5.4:
    commitment_hash, transaction_hash, chain_id, contract_address, block_number, status, project_reference
    Zero citizen PII is stored or exposed here.
    """
    class Meta:
        model = OnChainZKReceipt
        fields = [
            "id",
            "commitment_hash",
            "transaction_hash",
            "chain_id",
            "contract_address",
            "block_number",
            "status",
            "project_reference",
            "settlement_tranche",
            "agent_execution",
            "project",
            "public_inputs_json",
            "network_name",
            "created_at",
        ]
        read_only_fields = ["id", "created_at"]