from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.monitoring.health import check_database_connectivity, get_scheduler_health

router = APIRouter(tags=["health"])


@router.get("/healthz")
async def healthz() -> dict[str, Any]:
    return {
        "status": "ok",
        "service": "feedwatch-api",
        "timestamp": datetime.now(UTC).isoformat(),
    }


@router.get("/readyz")
async def readyz(response: Response, db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    db_ok, db_err = await check_database_connectivity(db)
    sched_info = await get_scheduler_health(db) if db_ok else {"healthy": False, "workers": []}

    if not db_ok:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE

    return {
        "status": "ready" if db_ok else "degraded",
        "database": {"connected": db_ok, "error": db_err},
        "scheduler": sched_info,
        "timestamp": datetime.now(UTC).isoformat(),
    }
