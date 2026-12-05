"""端口实现：把契约方法转给 store / read，不另写一套口径。"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

from core.ports.billing import (
    BillingSample,
    CostAggregate,
    CostQuery,
    ModelTemplateEstimate,
    PendingSettlement,
    SettledCandidate,
    TaskCost,
    TemplateEstimate,
)
from infra.billing import read, store


class BillingService:
    async def record_sample(
        self,
        *,
        source: str,
        task_id: str,
        owner_id: str,
        provider: str,
        model: str | None,
        template_key: str | None,
        template_version: str | None,
        template_name: str | None,
        billing_mode: str | None,
        task_state: str | None,
        sample: BillingSample,
        occurred_at: datetime | None = None,
    ) -> None:
        await store.append_event(
            source=source,
            task_id=task_id,
            owner_id=owner_id,
            provider=provider,
            model=model,
            template_key=template_key,
            template_version=template_version,
            template_name=template_name,
            billing_mode=billing_mode,
            task_state=task_state,
            sample=sample,
            occurred_at=occurred_at,
        )

    async def task_costs(self, *, source: str, task_ids: Sequence[str]) -> dict[str, TaskCost]:
        return await read.task_costs(source=source, task_ids=task_ids)

    async def template_estimate(
        self,
        *,
        key: str,
        version: str | None,
        model: str | None = None,
        window_days: int = 30,
        min_samples: int = 3,
    ) -> TemplateEstimate:
        return await read.template_estimate(
            key=key,
            version=version,
            model=model,
            window_days=window_days,
            min_samples=min_samples,
        )

    async def template_model_estimates(
        self,
        *,
        key: str,
        version: str | None,
        models: Sequence[str],
        window_days: int = 30,
        min_samples: int = 3,
    ) -> tuple[ModelTemplateEstimate, ...]:
        return await read.template_model_estimates(
            key=key,
            version=version,
            models=models,
            window_days=window_days,
            min_samples=min_samples,
        )

    async def usage_cost(self, query: CostQuery) -> CostAggregate:
        return await read.usage_cost(query)

    async def pending_settlements(
        self, *, lookback_hours: int = 24, limit: int = 200
    ) -> tuple[PendingSettlement, ...]:
        return await read.pending_settlements(lookback_hours=lookback_hours, limit=limit)

    async def recent_settled(
        self, *, providers: Sequence[str], lookback_hours: int = 24, limit: int = 200
    ) -> tuple[SettledCandidate, ...]:
        return await read.recent_settled(
            providers=providers, lookback_hours=lookback_hours, limit=limit
        )


__all__ = ["BillingService"]