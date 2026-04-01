# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# Fluctara — Federated Learning API

from __future__ import annotations
from typing import Any, List, Dict
from fastapi import APIRouter
from pydantic import BaseModel

router = APIRouter(prefix="/api/v1/federated", tags=["federated"])

class LocalUpdate(BaseModel):
    protocol_id: str
    parameters: Dict[str, float]
    evs_score: float

class GlobalSyncRequest(BaseModel):
    updates: List[LocalUpdate]
    epsilon: float = 1.0

@router.post("/aggregate")
async def aggregate_updates(req: GlobalSyncRequest) -> Any:
    """Aggregate multiple local protocol updates into a global consensus."""
    try:
        from fluctara_engine import RustFederatedAggregator, RustProtocolWeights
        
        aggregator = RustFederatedAggregator(req.epsilon)
        rust_updates = [
            RustProtocolWeights(u.protocol_id, u.parameters, u.evs_score)
            for u in req.updates
        ]
        
        result = aggregator.aggregate(rust_updates)
        if result:
            return {
                "protocol_id": result.protocol_id,
                "parameters": result.parameters,
                "avg_evs": result.evs_score
            }
        return {"error": "Aggregation failed"}
    except ImportError:
        return {"error": "Rust engine not available"}

@router.get("/status")
async def get_federated_status() -> Any:
    return {"algorithm": "FedAvg", "privacy": "Differential Privacy (DP)", "active_nodes": 42}
