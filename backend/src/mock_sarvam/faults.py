"""Which faults to inject, and how often. Probabilities run from 0 to 1."""

import random
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

Probability = Annotated[float, Field(ge=0, le=1)]
Seconds = Annotated[float, Field(ge=0, le=600)]


class Faults(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rate_limited: Probability = 0
    retry_after_seconds: Seconds | None = 2
    overloaded: Probability = 0
    no_credits: bool = False
    slow: Probability = 0
    slow_seconds: Seconds = 5
    slow_only: Literal["transcribe", "create", "start", "status"] | None = None
    webhook_missing: Probability = 0
    webhook_duplicate: Probability = 0
    webhook_out_of_order: Probability = 0
    webhook_late: Probability = 0
    webhook_late_seconds: Seconds = 20
    job_fails: Probability = 0

    rest_seconds: Seconds = 0.4
    processing_seconds: Seconds = 4


def happens(probability: float) -> bool:
    return random.random() < probability
