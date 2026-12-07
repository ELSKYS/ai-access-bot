"""Service container wiring all domain services."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from sqlalchemy.ext.asyncio import AsyncEngine

from app.config import Settings
from app.db.engine import create_db_engine
from app.services.access import AccessService
from app.services.admin import AdminService
from app.services.binding import BindingService
from app.services.chat import ChatService
from app.services.identity import IdentityService
from app.services.llm import ChatProvider, LLMService
from app.services.memory import MemoryService
from app.services.payments import PaymentService
from app.services.quota import QuotaService
from app.services.ratelimit import RateLimitService
from app.services.redeem import RedeemService
from app.services.status import StatusService
from app.timeutil import now_ts


@dataclass
class Services:
    settings: Settings
    engine: AsyncEngine
    owns_engine: bool
    identity: IdentityService
    quota: QuotaService
    access: AccessService
    ratelimit: RateLimitService
    llm: LLMService
    memory: MemoryService
    chat: ChatService
    payments: PaymentService
    redeem: RedeemService
    binding: BindingService
    admin: AdminService
    status: StatusService

    async def close(self) -> None:
        if self.owns_engine:
            await self.engine.dispose()


def build_services(
    settings: Settings,
    *,
    engine: AsyncEngine | None = None,
    provider: ChatProvider | None = None,
    clock: Callable[[], int] = now_ts,
) -> Services:
    owns_engine = engine is None
    eng = engine or create_db_engine(settings)
    identity = IdentityService(eng, clock=clock)
    quota = QuotaService(eng)
    access = AccessService(eng, settings, quota, clock=clock)
    ratelimit = RateLimitService(eng, clock=clock)
    llm = LLMService(eng, settings, provider=provider, clock=clock)
    memory = MemoryService(eng, settings, clock=clock)
    chat = ChatService(
        engine=eng,
        settings=settings,
        identity=identity,
        access=access,
        memory=memory,
        llm=llm,
        clock=clock,
    )
    payments = PaymentService(eng, settings, identity, clock=clock)
    redeem = RedeemService(eng, settings, ratelimit, clock=clock)
    binding = BindingService(eng, settings, ratelimit, clock=clock)
    admin = AdminService(
        engine=eng,
        settings=settings,
        memory=memory,
        payments=payments,
        redeem=redeem,
        clock=clock,
    )
    status = StatusService(
        settings=settings,
        identity=identity,
        quota=quota,
        clock=clock,
    )
    return Services(
        settings=settings,
        engine=eng,
        owns_engine=owns_engine,
        identity=identity,
        quota=quota,
        access=access,
        ratelimit=ratelimit,
        llm=llm,
        memory=memory,
        chat=chat,
        payments=payments,
        redeem=redeem,
        binding=binding,
        admin=admin,
        status=status,
    )
