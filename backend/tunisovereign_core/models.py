from decimal import Decimal
import uuid
from django.contrib.auth.models import AbstractUser
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models


class WorkCategory(models.TextChoices):
    ROADS = "ROADS", "Road Construction & Repair"
    LIGHTING = "LIGHTING", "Public Street Lighting"
    SCHOOLS = "SCHOOLS", "School Renovation & Facilities"
    WASTE = "WASTE", "Waste Collection & Sanitation"
    PUBLIC_SPACES = "PUBLIC_SPACES", "Parks & Public Spaces"
    WATER_NETWORK = "WATER_NETWORK", "Municipal Water & Drainage"
    OTHER = "OTHER", "Other Municipal Infrastructure"


class Governorate(models.Model):
    code = models.CharField(max_length=16, unique=True)
    name = models.CharField(max_length=64, unique=True, db_index=True)
    name_ar = models.CharField(max_length=64, blank=True)
    region = models.CharField(max_length=64, default="Interior")
    latitude = models.FloatField(default=35.167)
    longitude = models.FloatField(default=8.836)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return f"{self.name} ({self.code})"


class Municipality(models.Model):
    governorate = models.ForeignKey(
        Governorate, on_delete=models.CASCADE, related_name="municipalities"
    )
    code = models.CharField(max_length=24, unique=True)
    name = models.CharField(max_length=120, db_index=True)
    population = models.PositiveIntegerField(default=0)
    latitude = models.FloatField(default=35.167)
    longitude = models.FloatField(default=8.836)
    location_is_simulated = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["governorate__name", "name"]
        constraints = [
            models.UniqueConstraint(
                fields=["governorate", "name"], name="uniq_municipality_per_governorate"
            )
        ]

    def __str__(self) -> str:
        return f"{self.name} - {self.governorate.name}"


class StakeholderUser(AbstractUser):
    class Role(models.TextChoices):
        COOP_MEMBER = "COOP_MEMBER", "Farmer / Citizen / Field Operator"
        REGIONAL_AUDITOR = "REGIONAL_AUDITOR", "Regional GDA / PCT / Municipal Auditor"
        NATIONAL_ADMIN = "NATIONAL_ADMIN", "Governorate / National Ministry Admin"
        AGENT_SERVICE = "AGENT_SERVICE", "Autonomous AI Agent & MCP Service Account"

    role = models.CharField(
        max_length=24, choices=Role.choices, default=Role.COOP_MEMBER, db_index=True
    )
    governorate = models.CharField(max_length=64, db_index=True, default="Kasserine")
    municipality = models.ForeignKey(
        Municipality,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="stakeholders",
    )
    wallet_address = models.CharField(max_length=42, blank=True, null=True)
    preferred_dialect = models.CharField(max_length=16, default="ar-TN")
    # Salted cryptographic commitment of residency/eligibility; raw CIN is never stored or exposed
    residency_commitment_hash = models.CharField(max_length=66, blank=True, default="")

    def __str__(self) -> str:
        return f"{self.username} [{self.role}]"


class MunicipalBudget(models.Model):
    class Status(models.TextChoices):
        DRAFT = "DRAFT", "Draft"
        ACTIVE = "ACTIVE", "Active"
        CLOSED = "CLOSED", "Closed"

    municipality = models.ForeignKey(
        Municipality, on_delete=models.CASCADE, related_name="budgets"
    )
    fiscal_year = models.PositiveIntegerField(db_index=True)
    total_envelope_tnd = models.DecimalField(
        max_digits=14, decimal_places=3, validators=[MinValueValidator(Decimal("0.000"))]
    )
    participatory_pool_tnd = models.DecimalField(
        max_digits=14, decimal_places=3, validators=[MinValueValidator(Decimal("0.000"))]
    )
    allocated_tnd = models.DecimalField(
        max_digits=14, decimal_places=3, default=Decimal("0.000")
    )
    disbursed_tnd = models.DecimalField(
        max_digits=14, decimal_places=3, default=Decimal("0.000")
    )
    status = models.CharField(
        max_length=16, choices=Status.choices, default=Status.ACTIVE
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-fiscal_year", "municipality__name"]
        constraints = [
            models.UniqueConstraint(
                fields=["municipality", "fiscal_year"],
                name="uniq_budget_municipality_year",
            ),
            models.CheckConstraint(
                condition=models.Q(participatory_pool_tnd__lte=models.F("total_envelope_tnd")),
                name="chk_participatory_pool_lte_total_envelope",
            ),
        ]

    def clean(self):
        if self.participatory_pool_tnd > self.total_envelope_tnd:
            raise ValidationError(
                "Participatory pool cannot exceed total municipal budget envelope."
            )

    def __str__(self) -> str:
        return f"{self.municipality.name} ({self.fiscal_year})"


class ProposalCluster(models.Model):
    class Status(models.TextChoices):
        OPEN = "OPEN", "Open for Grouping"
        REVIEWED = "REVIEWED", "Reviewed by Auditor"
        MERGED = "MERGED", "Consolidated into Canonical Proposal"
        ARCHIVED = "ARCHIVED", "Archived"

    municipality = models.ForeignKey(
        Municipality, on_delete=models.CASCADE, related_name="proposal_clusters"
    )
    cluster_code = models.CharField(max_length=24, unique=True)
    title = models.CharField(max_length=200)
    category = models.CharField(
        max_length=24, choices=WorkCategory.choices, default=WorkCategory.ROADS
    )
    summary = models.TextField(blank=True)
    similarity_threshold = models.FloatField(
        default=0.78, validators=[MinValueValidator(0.0), MaxValueValidator(1.0)]
    )
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.OPEN)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.cluster_code}: {self.title}"


class PublicWorkProposal(models.Model):
    class Language(models.TextChoices):
        AR_TN = "ar-TN", "Tunisian Derja"
        FR = "fr", "French"

    class Status(models.TextChoices):
        SUBMITTED = "SUBMITTED", "Submitted"
        CLUSTERED = "CLUSTERED", "Clustered / Deduplicated"
        ESTIMATED = "ESTIMATED", "Cost Estimated"
        IN_FUNDING = "IN_FUNDING", "In Quadratic Funding Round"
        APPROVED = "APPROVED", "Approved for Execution"
        REJECTED = "REJECTED", "Rejected"

    proposal_code = models.CharField(max_length=24, unique=True)
    municipality = models.ForeignKey(
        Municipality, on_delete=models.CASCADE, related_name="proposals"
    )
    cluster = models.ForeignKey(
        ProposalCluster,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="proposals",
    )
    # Kept strictly private in DB; never serialized to public endpoints or sent on-chain
    submitted_by = models.ForeignKey(
        StakeholderUser, on_delete=models.CASCADE, related_name="submitted_proposals"
    )
    title = models.CharField(max_length=200)
    description = models.TextField()
    language = models.CharField(
        max_length=10, choices=Language.choices, default=Language.AR_TN
    )
    category = models.CharField(
        max_length=24, choices=WorkCategory.choices, default=WorkCategory.ROADS, db_index=True
    )
    zone_name = models.CharField(max_length=120)
    latitude = models.FloatField(null=True, blank=True)
    longitude = models.FloatField(null=True, blank=True)
    location_is_simulated = models.BooleanField(default=True)
    evidence_reference = models.CharField(max_length=255, blank=True)
    similarity_score = models.FloatField(
        null=True,
        blank=True,
        validators=[MinValueValidator(0.0), MaxValueValidator(1.0)],
    )
    status = models.CharField(
        max_length=16, choices=Status.choices, default=Status.SUBMITTED, db_index=True
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["municipality", "status", "-created_at"]),
        ]

    def __str__(self) -> str:
        return f"{self.proposal_code} - {self.title}"


class CostEstimate(models.Model):
    proposal = models.ForeignKey(
        PublicWorkProposal, on_delete=models.CASCADE, related_name="cost_estimates"
    )
    estimate_code = models.CharField(max_length=24, unique=True)
    methodology_reference = models.CharField(
        max_length=160, default="Tunisian Municipal Reference Price Schedule 2026"
    )
    materials_subtotal_tnd = models.DecimalField(
        max_digits=14, decimal_places=3, default=Decimal("0.000")
    )
    labor_cost_tnd = models.DecimalField(
        max_digits=14, decimal_places=3, default=Decimal("0.000")
    )
    other_justified_costs_tnd = models.DecimalField(
        max_digits=14, decimal_places=3, default=Decimal("0.000")
    )
    contingency_pct = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal("5.00"),
        validators=[MinValueValidator(Decimal("0.00")), MaxValueValidator(Decimal("30.00"))],
    )
    total_estimated_tnd = models.DecimalField(
        max_digits=14, decimal_places=3, default=Decimal("0.000")
    )
    is_active = models.BooleanField(default=True)
    computed_by = models.CharField(max_length=64, default="deterministic_cost_engine_v1")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.estimate_code} ({self.total_estimated_tnd} TND)"


class CostEstimateLine(models.Model):
    cost_estimate = models.ForeignKey(
        CostEstimate, on_delete=models.CASCADE, related_name="lines"
    )
    line_number = models.PositiveIntegerField()
    item_description = models.CharField(max_length=200)
    unit = models.CharField(max_length=32)
    quantity = models.DecimalField(
        max_digits=12, decimal_places=3, validators=[MinValueValidator(Decimal("0.001"))]
    )
    unit_price_tnd = models.DecimalField(
        max_digits=12, decimal_places=3, validators=[MinValueValidator(Decimal("0.000"))]
    )
    line_total_tnd = models.DecimalField(
        max_digits=14, decimal_places=3, default=Decimal("0.000")
    )
    price_source_ref = models.CharField(max_length=120, blank=True)

    class Meta:
        ordering = ["line_number"]
        constraints = [
            models.UniqueConstraint(
                fields=["cost_estimate", "line_number"],
                name="uniq_line_number_per_estimate",
            )
        ]

    def save(self, *args, **kwargs):
        self.line_total_tnd = (self.quantity * self.unit_price_tnd).quantize(Decimal("0.001"))
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"Line {self.line_number}: {self.item_description}"


class FundingRound(models.Model):
    class Status(models.TextChoices):
        UPCOMING = "UPCOMING", "Upcoming"
        OPEN = "OPEN", "Open for Citizen Voting"
        CALCULATING = "CALCULATING", "Calculating Quadratic Match"
        FINALIZED = "FINALIZED", "Finalized"
        CANCELLED = "CANCELLED", "Cancelled"

    municipality = models.ForeignKey(
        Municipality, on_delete=models.CASCADE, related_name="funding_rounds"
    )
    budget = models.ForeignKey(
        MunicipalBudget, on_delete=models.CASCADE, related_name="funding_rounds"
    )
    round_code = models.CharField(max_length=24, unique=True)
    title = models.CharField(max_length=160)
    matching_pool_tnd = models.DecimalField(
        max_digits=14, decimal_places=3, validators=[MinValueValidator(Decimal("0.000"))]
    )
    max_contribution_per_voter_tnd = models.DecimalField(
        max_digits=12,
        decimal_places=3,
        default=Decimal("500.000"),
        validators=[MinValueValidator(Decimal("1.000"))],
    )
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField()
    status = models.CharField(
        max_length=16, choices=Status.choices, default=Status.OPEN, db_index=True
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-starts_at"]

    def clean(self):
        if self.ends_at <= self.starts_at:
            raise ValidationError("Funding round end date must be after start date.")
        if self.budget_id and self.municipality_id and self.budget.municipality_id != self.municipality_id:
            raise ValidationError("Budget must belong to the same municipality.")

    def __str__(self) -> str:
        return f"{self.round_code} - {self.title}"


class QuadraticVote(models.Model):
    funding_round = models.ForeignKey(
        FundingRound, on_delete=models.CASCADE, related_name="votes"
    )
    proposal = models.ForeignKey(
        PublicWorkProposal, on_delete=models.CASCADE, related_name="quadratic_votes"
    )
    # Private voter reference; never exposed publicly or on-chain
    voter = models.ForeignKey(
        StakeholderUser, on_delete=models.CASCADE, related_name="quadratic_votes"
    )
    contribution_tnd = models.DecimalField(
        max_digits=12, decimal_places=3, validators=[MinValueValidator(Decimal("1.000"))]
    )
    vote_weight = models.DecimalField(
        max_digits=14, decimal_places=6, default=Decimal("0.000000")
    )
    # Soulbound ZK residency proof hash (proves municipal residency without revealing voter identity)
    voter_eligibility_commitment = models.CharField(max_length=66)
    is_valid = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["funding_round", "proposal", "voter"],
                name="uniq_one_vote_per_voter_proposal_round",
            )
        ]

    def clean(self):
        if self.funding_round_id and self.contribution_tnd > self.funding_round.max_contribution_per_voter_tnd:
            raise ValidationError(
                f"Contribution exceeds maximum allowed ({self.funding_round.max_contribution_per_voter_tnd} TND)."
            )

    def __str__(self) -> str:
        return f"Vote {self.id} on {self.proposal.proposal_code} ({self.contribution_tnd} TND)"


class FundingAllocation(models.Model):
    funding_round = models.ForeignKey(
        FundingRound, on_delete=models.CASCADE, related_name="allocations"
    )
    proposal = models.ForeignKey(
        PublicWorkProposal, on_delete=models.CASCADE, related_name="funding_allocations"
    )
    unique_voters_count = models.PositiveIntegerField(default=0)
    direct_contributions_tnd = models.DecimalField(
        max_digits=14, decimal_places=3, default=Decimal("0.000")
    )
    quadratic_match_tnd = models.DecimalField(
        max_digits=14, decimal_places=3, default=Decimal("0.000")
    )
    total_allocated_tnd = models.DecimalField(
        max_digits=14, decimal_places=3, default=Decimal("0.000")
    )
    matching_share_pct = models.FloatField(default=0.0)
    rank = models.PositiveIntegerField(default=1)
    is_selected = models.BooleanField(default=False)
    computed_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["rank", "-total_allocated_tnd"]
        constraints = [
            models.UniqueConstraint(
                fields=["funding_round", "proposal"],
                name="uniq_allocation_per_round_proposal",
            )
        ]

    def __str__(self) -> str:
        return f"Allocation {self.proposal.proposal_code}: {self.total_allocated_tnd} TND"


class PublicWorkProject(models.Model):
    class Status(models.TextChoices):
        PLANNED = "PLANNED", "Planned"
        IN_PROGRESS = "IN_PROGRESS", "In Progress"
        PAUSED_ANOMALY = "PAUSED_ANOMALY", "Paused Due to Anomaly"
        COMPLETED = "COMPLETED", "Completed"
        CANCELLED = "CANCELLED", "Cancelled"

    project_code = models.CharField(max_length=24, unique=True)
    proposal = models.OneToOneField(
        PublicWorkProposal, on_delete=models.CASCADE, related_name="project"
    )
    municipality = models.ForeignKey(
        Municipality, on_delete=models.CASCADE, related_name="projects"
    )
    funding_allocation = models.OneToOneField(
        FundingAllocation,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="project",
    )
    project_manager = models.ForeignKey(
        StakeholderUser,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="managed_projects",
    )
    title = models.CharField(max_length=200)
    approved_budget_tnd = models.DecimalField(
        max_digits=14, decimal_places=3, validators=[MinValueValidator(Decimal("0.000"))]
    )
    total_disbursed_tnd = models.DecimalField(
        max_digits=14, decimal_places=3, default=Decimal("0.000")
    )
    overall_progress_pct = models.FloatField(
        default=0.0, validators=[MinValueValidator(0.0), MaxValueValidator(100.0)]
    )
    start_date = models.DateField()
    expected_end_date = models.DateField()
    latitude = models.FloatField(default=35.167)
    longitude = models.FloatField(default=8.836)
    location_is_simulated = models.BooleanField(default=True)
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.PLANNED, db_index=True
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.project_code} - {self.title}"


class ProjectMilestone(models.Model):
    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending"
        IN_PROGRESS = "IN_PROGRESS", "In Progress"
        COMPLETED = "COMPLETED", "Completed"
        FLAGGED = "FLAGGED", "Flagged for Audit"

    project = models.ForeignKey(
        PublicWorkProject, on_delete=models.CASCADE, related_name="milestones"
    )
    sequence_number = models.PositiveIntegerField()
    title = models.CharField(max_length=160)
    description = models.TextField(blank=True)
    target_progress_pct = models.FloatField(
        validators=[MinValueValidator(0.0), MaxValueValidator(100.0)]
    )
    actual_progress_pct = models.FloatField(
        default=0.0, validators=[MinValueValidator(0.0), MaxValueValidator(100.0)]
    )
    planned_budget_tnd = models.DecimalField(
        max_digits=14, decimal_places=3, validators=[MinValueValidator(Decimal("0.000"))]
    )
    due_date = models.DateField()
    status = models.CharField(
        max_length=16, choices=Status.choices, default=Status.PENDING
    )
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["sequence_number"]
        constraints = [
            models.UniqueConstraint(
                fields=["project", "sequence_number"],
                name="uniq_milestone_sequence_per_project",
            )
        ]

    def __str__(self) -> str:
        return f"{self.project.project_code} M{self.sequence_number}: {self.title}"


class InspectionEvent(models.Model):
    """
    Aligned with Shared Contract 5.1 (event_id, project_id, milestone_id, municipality_id, etc.).
    """
    event_id = models.CharField(max_length=32, unique=True, db_index=True)
    project = models.ForeignKey(
        PublicWorkProject, on_delete=models.CASCADE, related_name="inspections"
    )
    milestone = models.ForeignKey(
        ProjectMilestone,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="inspections",
    )
    municipality = models.ForeignKey(
        Municipality, on_delete=models.CASCADE, related_name="inspections"
    )
    inspector = models.ForeignKey(
        StakeholderUser,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="submitted_inspections",
    )
    timestamp = models.DateTimeField(db_index=True)
    reported_progress_pct = models.FloatField(
        validators=[MinValueValidator(0.0), MaxValueValidator(100.0)]
    )
    expected_progress_pct = models.FloatField(
        validators=[MinValueValidator(0.0), MaxValueValidator(100.0)]
    )
    disbursed_amount = models.DecimalField(
        max_digits=14, decimal_places=3, validators=[MinValueValidator(Decimal("0.000"))]
    )
    completed_work_value = models.DecimalField(
        max_digits=14, decimal_places=3, validators=[MinValueValidator(Decimal("0.000"))]
    )
    latitude = models.FloatField(default=35.167)
    longitude = models.FloatField(default=8.836)
    location_is_simulated = models.BooleanField(default=True)
    evidence_reference = models.CharField(max_length=255, blank=True)
    ingestion_protocol = models.CharField(max_length=16, default="gRPC")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-timestamp"]
        indexes = [
            models.Index(fields=["project", "-timestamp"]),
        ]

    def __str__(self) -> str:
        return f"{self.event_id} ({self.project.project_code})"


class AnomalyAndForecastEvent(models.Model):
    """
    Aligned with Shared Contract 5.2 (event_id, is_anomaly, anomaly_score, severity, reasons, model_version).
    """
    class Severity(models.TextChoices):
        LOW = "LOW", "Low"
        MEDIUM = "MEDIUM", "Medium"
        HIGH = "HIGH", "High"
        CRITICAL = "CRITICAL", "Critical Breach / Progress-Disbursement Gap"

    inspection_event = models.OneToOneField(
        InspectionEvent,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="anomaly_result",
    )
    project = models.ForeignKey(
        PublicWorkProject,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="anomalies",
    )
    detected_at = models.DateTimeField(auto_now_add=True)
    is_anomaly = models.BooleanField(default=False, db_index=True)
    anomaly_score = models.FloatField(
        validators=[MinValueValidator(0.0), MaxValueValidator(1.0)]
    )
    severity = models.CharField(
        max_length=16, choices=Severity.choices, default=Severity.LOW, db_index=True
    )
    reasons = models.JSONField(default=list)
    model_version = models.CharField(max_length=64, default="baladiya-anomaly-v1")
    forecasted_delay_days = models.FloatField(default=0.0)

    class Meta:
        ordering = ["-detected_at"]

    def __str__(self) -> str:
        ref = self.inspection_event.event_id if self.inspection_event else f"ANOM-{self.id}"
        return f"{ref} [{self.severity}]"


class AgentLoopExecution(models.Model):
    """
    Aligned with Shared Contract 5.3 (thread_id, proposal_id, status, current_step, approval_required, etc.).
    """
    class Status(models.TextChoices):
        RUNNING = "RUNNING", "Running"
        AWAITING_HUMAN_APPROVAL = "AWAITING_HUMAN_APPROVAL", "Awaiting Human Approval"
        APPROVED = "APPROVED", "Approved"
        REJECTED = "REJECTED", "Rejected"
        COMPLETED = "COMPLETED", "Completed"
        FAILED = "FAILED", "Failed"

    thread_id = models.CharField(max_length=64, unique=True, db_index=True)
    proposal = models.ForeignKey(
        PublicWorkProposal,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="agent_executions",
    )
    project = models.ForeignKey(
        PublicWorkProject,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="agent_executions",
    )
    cost_estimate = models.ForeignKey(
        CostEstimate, on_delete=models.SET_NULL, null=True, blank=True
    )
    funding_allocation = models.ForeignKey(
        FundingAllocation, on_delete=models.SET_NULL, null=True, blank=True
    )
    anomaly_event = models.ForeignKey(
        AnomalyAndForecastEvent, on_delete=models.SET_NULL, null=True, blank=True
    )
    trigger_source = models.CharField(max_length=64, default="REST_Darja_Proposal")
    darja_transcript = models.TextField(blank=True)
    status = models.CharField(
        max_length=32, choices=Status.choices, default=Status.RUNNING, db_index=True
    )
    current_step = models.CharField(max_length=64, default="intake")
    approval_required = models.BooleanField(default=False)
    parsed_intent_json = models.JSONField(default=dict)
    mcp_tools_invoked = models.JSONField(default=list)
    skills_executed = models.JSONField(default=list)
    explanation = models.TextField(blank=True)
    confidence_score = models.FloatField(default=0.0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.thread_id} [{self.status}]"


class SettlementTranche(models.Model):
    class Status(models.TextChoices):
        PENDING_APPROVAL = "PENDING_APPROVAL", "Pending Human Approval"
        APPROVED = "APPROVED", "Approved for Blockchain Settlement"
        SETTLED_ON_CHAIN = "SETTLED_ON_CHAIN", "Settled On-Chain"
        REJECTED = "REJECTED", "Rejected"

    tranche_code = models.CharField(max_length=24, unique=True)
    project = models.ForeignKey(
        PublicWorkProject, on_delete=models.CASCADE, related_name="tranches"
    )
    milestone = models.ForeignKey(
        ProjectMilestone,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="tranches",
    )
    tranche_number = models.PositiveIntegerField()
    amount_tnd = models.DecimalField(
        max_digits=14, decimal_places=3, validators=[MinValueValidator(Decimal("0.001"))]
    )
    status = models.CharField(
        max_length=24, choices=Status.choices, default=Status.PENDING_APPROVAL, db_index=True
    )
    created_at = models.DateTimeField(auto_now_add=True)
    settled_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["project", "tranche_number"]
        constraints = [
            models.UniqueConstraint(
                fields=["project", "tranche_number"],
                name="uniq_tranche_number_per_project",
            )
        ]

    def __str__(self) -> str:
        return f"{self.tranche_code} ({self.amount_tnd} TND)"


class HumanApproval(models.Model):
    class ActionType(models.TextChoices):
        PROPOSAL_BUDGET_APPROVAL = "PROPOSAL_BUDGET_APPROVAL", "Proposal Budget Approval"
        FUNDING_ALLOCATION_RELEASE = "FUNDING_ALLOCATION_RELEASE", "Quadratic Funding Release"
        TRANCHE_DISBURSEMENT = "TRANCHE_DISBURSEMENT", "Settlement Tranche Disbursement"
        ANOMALY_OVERRIDE = "ANOMALY_OVERRIDE", "Anomaly Hold Override"

    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending Review"
        APPROVED = "APPROVED", "Approved"
        REJECTED = "REJECTED", "Rejected"

    approval_code = models.CharField(max_length=24, unique=True)
    action_type = models.CharField(max_length=32, choices=ActionType.choices)
    proposal = models.ForeignKey(
        PublicWorkProposal,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="approvals",
    )
    project = models.ForeignKey(
        PublicWorkProject,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="approvals",
    )
    settlement_tranche = models.OneToOneField(
        SettlementTranche,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="human_approval",
    )
    agent_execution = models.ForeignKey(
        AgentLoopExecution,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="human_approvals",
    )
    requested_amount_tnd = models.DecimalField(
        max_digits=14, decimal_places=3, default=Decimal("0.000")
    )
    reason = models.TextField()
    status = models.CharField(
        max_length=16, choices=Status.choices, default=Status.PENDING, db_index=True
    )
    requested_by = models.ForeignKey(
        StakeholderUser,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="requested_approvals",
    )
    reviewed_by = models.ForeignKey(
        StakeholderUser,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="reviewed_approvals",
    )
    reviewer_notes = models.TextField(blank=True)
    requested_at = models.DateTimeField(auto_now_add=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-requested_at"]

    def __str__(self) -> str:
        return f"{self.approval_code} [{self.status}]"


class OnChainZKReceipt(models.Model):
    """
    Aligned with Shared Contract 5.4 (commitment_hash, transaction_hash, chain_id, contract_address, block_number, status, project_reference).
    Stores ONLY verifiable on-chain metadata and commitment hashes — never citizen PII.
    """
    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending Confirmation"
        CONFIRMED = "CONFIRMED", "Confirmed On-Chain"
        FAILED = "FAILED", "Transaction Failed"

    settlement_tranche = models.OneToOneField(
        SettlementTranche,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="zk_receipt",
    )
    agent_execution = models.ForeignKey(
        AgentLoopExecution,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="zk_receipts",
    )
    project = models.ForeignKey(
        PublicWorkProject,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="zk_receipts",
    )
    commitment_hash = models.CharField(max_length=66, unique=True)
    transaction_hash = models.CharField(max_length=66, unique=True)
    chain_id = models.PositiveIntegerField(default=31337)
    contract_address = models.CharField(max_length=42)
    block_number = models.PositiveIntegerField()
    status = models.CharField(
        max_length=16, choices=Status.choices, default=Status.CONFIRMED, db_index=True
    )
    project_reference = models.CharField(max_length=32, db_index=True)
    public_inputs_json = models.JSONField(default=dict)
    network_name = models.CharField(max_length=32, default="Foundry-Anvil-Local")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-block_number", "-created_at"]

    def __str__(self) -> str:
        return f"{self.project_reference} -> {self.transaction_hash[:12]}... [{self.status}]"