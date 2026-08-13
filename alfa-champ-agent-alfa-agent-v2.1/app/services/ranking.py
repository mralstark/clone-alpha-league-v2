from __future__ import annotations

import math

from app.config import Settings
from app.schemas import BankEffect, CandidateSpec, SimulationResult


class CandidateRanker:
    def __init__(self, settings: Settings):
        self.settings = settings

    def score(
        self,
        candidate: CandidateSpec,
        simulation: SimulationResult,
        bank_effect: BankEffect,
        evidence_score: float = 0.0,
    ) -> float:
        del bank_effect  # Bank economics never influence the client recommendation.
        scale = max(1_000.0, candidate.budget)
        profit_score = (math.tanh(simulation.expected_profit_delta / scale) + 1) / 2
        tail_risk_penalty = min(1.0, simulation.cvar10_loss / max(scale, 1.0))
        cost_penalty = min(1.0, candidate.budget / max(self.settings.default_max_budget, 1.0))

        score = (
            self.settings.rank_success_weight * simulation.success_probability
            + self.settings.rank_profit_weight * profit_score
            - self.settings.rank_cash_risk_weight
            * simulation.cash_reserve_breach_probability
            - self.settings.rank_worst_case_weight * tail_risk_penalty
            - self.settings.rank_cost_weight * cost_penalty
            - self.settings.rank_uncertainty_weight * simulation.uncertainty_score
            + self.settings.rank_evidence_weight * max(0.0, min(1.0, evidence_score))
        )
        return round(float(score), 6)
