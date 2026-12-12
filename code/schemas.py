"""Output schema for one plan row (problem_statement.md + dataset/output_json.md).

Required fields and allowed values are strict; extra keys are allowed where the
contract invites them (forecasts, uncertainty, feasibility, counts behind a value).
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictFloat, StrictInt, StrictStr, field_validator

Number = StrictInt | StrictFloat
Status = Literal["confirmed", "pending", "unavailable", "partial_window", "projected"]
NonEmpty = Annotated[StrictStr, Field(min_length=1)]


class _Open(BaseModel):
    model_config = ConfigDict(extra="allow")


class ScopeRef(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scope_id: NonEmpty


class Allocation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ad_variant_id: NonEmpty
    scope: ScopeRef
    allocation_usd: Annotated[Number, Field(ge=0)]


class MetricBlock(_Open):
    name: NonEmpty
    value: Number | None
    unit: NonEmpty
    status: Status


class SecondaryBlock(MetricBlock):
    operator: Literal["<=", ">="]
    limit: Number
    meets_limit: StrictBool | None


class DecisionMetric(_Open):
    ad_variant_id: NonEmpty
    scope: ScopeRef
    primary: MetricBlock
    secondary: SecondaryBlock


class CreativeRec(_Open):
    ad_variant_id: StrictStr | None
    element: NonEmpty
    proposed_change: NonEmpty
    reference: StrictStr | None = None


class Comparison(_Open):
    status: Literal["analyzed", "proposed"]
    comparison_id: StrictStr | None
    arms: list[StrictStr]
    varied: list[StrictStr]
    held_fixed: list[StrictStr]
    finding: StrictStr | None = None
    decision_rule: StrictStr | None = None


class EvidenceRef(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_id: NonEmpty
    detail: NonEmpty


class Plan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    allocations_json: list[Allocation]
    unallocated_budget_usd: Number
    decision_metrics_json: list[DecisionMetric]
    creative_recommendations_json: list[CreativeRec]
    comparisons_json: list[Comparison]
    evidence_refs_json: list[EvidenceRef]
    rationale: NonEmpty

    @field_validator("rationale")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("rationale is blank")
        return value.strip()
