from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import BayesianPosterior, Experiment, ExperimentOutcome
from app.schemas import BayesianEffect, DistributionSpec, SprintId, WorldModelOutput

PRIORS_PATH = Path(__file__).parents[1] / "data" / "world_model_priors.yaml"
PRIMARY_EFFECT: dict[str, str] = {
    SprintId.MORNING_DISCOUNT.value: "demand_multiplier",
    SprintId.REPEAT_BONUS.value: "repeat_multiplier",
    SprintId.MICRO_AD_TEST.value: "ad_revenue_multiplier",
    SprintId.PRODUCT_BUNDLE.value: "ticket_multiplier",
    SprintId.PRICE_CHANGE.value: "demand_multiplier",
    SprintId.OPENING_HOURS_CHANGE.value: "demand_multiplier",
    SprintId.WASTE_REDUCTION.value: "demand_multiplier",
    SprintId.INVENTORY_REBALANCE.value: "demand_multiplier",
    SprintId.NO_SHOW_PREVENTION.value: "repeat_multiplier",
}
BUSINESS_KINDS = ("horeca", "ecommerce", "beauty")
KIND_ALIASES = {"coffee_shop": "horeca", "cafe": "horeca"}


class BayesianPriorService:
    """Persistent Normal-Inverse-Gamma feedback over world-model effects."""

    version = "normal-inverse-gamma-v2"

    def __init__(self, min_prior_strength: float = 4.0, priors_path: Path = PRIORS_PATH):
        self.min_prior_strength = min_prior_strength
        self.priors_path = priors_path
        self.priors: dict[str, dict[str, Any]] = yaml.safe_load(
            priors_path.read_text(encoding="utf-8")
        )

    def seed(self, session: Session) -> int:
        count = 0
        for business_kind in BUSINESS_KINDS:
            for sprint_id, config in self.priors.items():
                confidence = float(config.get("confidence", 0.5))
                strength = max(self.min_prior_strength, 2.0 + confidence * 8.0)
                for raw_effect in config.get("effects", []):
                    effect = DistributionSpec.model_validate(raw_effect)
                    mean, variance = self._distribution_moments(effect)
                    row_id = self._row_id(business_kind, sprint_id, effect.metric)
                    row = session.get(BayesianPosterior, row_id)
                    if row is None:
                        session.add(
                            BayesianPosterior(
                                id=row_id,
                                business_kind=business_kind,
                                sprint_id=sprint_id,
                                metric=effect.metric,
                                prior_mean=mean,
                                prior_variance=variance,
                                posterior_mean=mean,
                                posterior_variance=variance,
                                prior_strength=strength,
                                observation_count=0,
                                source_outcome_ids=[],
                                model_version=self.version,
                            )
                        )
                    else:
                        row.prior_mean = mean
                        row.prior_variance = variance
                        row.prior_strength = strength
                        row.model_version = self.version
                        if row.observation_count == 0:
                            row.posterior_mean = mean
                            row.posterior_variance = variance
                    count += 1
        session.flush()
        return count

    def recompute(self, session: Session) -> list[BayesianEffect]:
        observations = self._observations(session)
        rows = list(session.scalars(select(BayesianPosterior)))
        updates: list[BayesianEffect] = []
        for row in rows:
            values = observations.get((row.business_kind, row.sprint_id, row.metric), [])
            samples = [value for _, value in values]
            mean, variance = self._posterior(
                row.prior_mean,
                row.prior_variance,
                row.prior_strength,
                samples,
            )
            row.posterior_mean = mean
            row.posterior_variance = variance
            row.observation_count = len(samples)
            row.source_outcome_ids = [outcome_id for outcome_id, _ in values]
            row.model_version = self.version
            updates.append(self._effect(row))
        session.flush()
        return updates

    def apply(
        self,
        session: Session,
        business_kind: str,
        sprint_id: SprintId,
        world: WorldModelOutput,
    ) -> WorldModelOutput:
        normalized_kind = KIND_ALIASES.get(business_kind, business_kind)
        rows = {
            row.metric: row
            for row in session.scalars(
                select(BayesianPosterior)
                .where(BayesianPosterior.sprint_id == sprint_id.value)
                .where(BayesianPosterior.business_kind == normalized_kind)
            )
        }
        effects: list[DistributionSpec] = []
        summaries: list[BayesianEffect] = []
        for effect in world.effects:
            row = rows.get(effect.metric)
            if row is None:
                effects.append(effect)
                continue
            summaries.append(self._effect(row))
            if row.observation_count == 0 or effect.distribution != "triangular":
                effects.append(effect)
                continue

            base_width = max(1e-6, effect.maximum - effect.minimum)
            posterior_std = math.sqrt(max(row.posterior_variance, 1e-10))
            half_width = max(base_width * 0.15, posterior_std * 1.75)
            lower_guard = max(0.05, effect.minimum - base_width)
            upper_guard = effect.maximum + base_width
            mode = min(upper_guard, max(lower_guard, row.posterior_mean))
            minimum = max(lower_guard, mode - half_width)
            maximum = min(upper_guard, mode + half_width)
            if minimum >= maximum:
                minimum = max(lower_guard, mode - base_width * 0.1)
                maximum = min(upper_guard, mode + base_width * 0.1)
            effects.append(
                effect.model_copy(update={"minimum": minimum, "mode": mode, "maximum": maximum})
            )

        total_observations = max((item.observation_count for item in summaries), default=0)
        confidence = min(0.95, world.confidence + min(0.15, total_observations * 0.015))
        assumptions = list(world.assumptions)
        if total_observations:
            assumptions.append(
                f"Bayesian posterior использует {total_observations} завершённых экспериментов."
            )
        else:
            assumptions.append(
                "Фактических outcome пока нет: Monte Carlo использует исходный экспертный prior."
            )
        return world.model_copy(
            update={
                "effects": effects,
                "assumptions": assumptions,
                "confidence": confidence,
                "version": f"{world.version}+{self.version}",
                "bayesian_updates": summaries,
            }
        )

    def summaries(
        self,
        session: Session,
        business_kind: str,
        sprint_id: SprintId,
    ) -> list[BayesianEffect]:
        normalized_kind = KIND_ALIASES.get(business_kind, business_kind)
        rows = session.scalars(
            select(BayesianPosterior)
            .where(BayesianPosterior.sprint_id == sprint_id.value)
            .where(BayesianPosterior.business_kind == normalized_kind)
            .order_by(BayesianPosterior.metric)
        )
        return [self._effect(row) for row in rows]

    def primary_summary(
        self,
        session: Session,
        business_kind: str,
        sprint_id: str,
    ) -> BayesianEffect | None:
        metric = PRIMARY_EFFECT.get(sprint_id)
        if metric is None:
            return None
        normalized_kind = KIND_ALIASES.get(business_kind, business_kind)
        row = session.get(
            BayesianPosterior,
            self._row_id(normalized_kind, sprint_id, metric),
        )
        return self._effect(row) if row is not None else None

    def _observations(
        self, session: Session
    ) -> dict[tuple[str, str, str], list[tuple[str, float]]]:
        grouped: dict[tuple[str, str, str], list[tuple[str, float]]] = {}
        rows = session.execute(
            select(Experiment, ExperimentOutcome).join(
                ExperimentOutcome, ExperimentOutcome.experiment_id == Experiment.id
            )
        ).all()
        for experiment, outcome in rows:
            sprint_id = str((experiment.action or {}).get("sprint_id", ""))
            raw_kind = str((experiment.state_before or {}).get("business_kind", "horeca"))
            business_kind = KIND_ALIASES.get(raw_kind, raw_kind)
            metric = PRIMARY_EFFECT.get(sprint_id)
            actual = outcome.actual_outcome or {}
            delta = actual.get("actual_target_delta")
            if metric is None or delta is None:
                continue
            multiplier = 1.0 + float(delta)
            if not math.isfinite(multiplier):
                continue
            grouped.setdefault((business_kind, sprint_id, metric), []).append(
                (outcome.id, multiplier)
            )
        return grouped

    @staticmethod
    def _posterior(
        prior_mean: float,
        prior_variance: float,
        prior_strength: float,
        samples: list[float],
    ) -> tuple[float, float]:
        if not samples:
            return prior_mean, prior_variance

        n = len(samples)
        sample_mean = sum(samples) / n
        sum_squared = sum((value - sample_mean) ** 2 for value in samples)
        kappa_0 = prior_strength
        alpha_0 = 3.0
        beta_0 = max(1e-10, prior_variance * (alpha_0 - 1.0))
        kappa_n = kappa_0 + n
        mean_n = (kappa_0 * prior_mean + n * sample_mean) / kappa_n
        alpha_n = alpha_0 + n / 2.0
        beta_n = (
            beta_0
            + 0.5 * sum_squared
            + (kappa_0 * n * (sample_mean - prior_mean) ** 2) / (2.0 * kappa_n)
        )
        predictive_variance = beta_n * (kappa_n + 1.0) / (alpha_n * kappa_n)
        return float(mean_n), float(max(predictive_variance, 1e-10))

    @staticmethod
    def _distribution_moments(effect: DistributionSpec) -> tuple[float, float]:
        low, high = effect.minimum, effect.maximum
        if effect.distribution == "triangular":
            mode = float(effect.mode)
            mean = (low + mode + high) / 3.0
            variance = (
                low * low + mode * mode + high * high - low * mode - low * high - mode * high
            ) / 18.0
            return mean, max(variance, 1e-10)
        mean = (low + high) / 2.0
        variance = (high - low) ** 2 / (12.0 if effect.distribution == "uniform" else 20.0)
        return mean, max(variance, 1e-10)

    @staticmethod
    def _row_id(business_kind: str, sprint_id: str, metric: str) -> str:
        return f"{business_kind}:{sprint_id}:{metric}"

    def _effect(self, row: BayesianPosterior) -> BayesianEffect:
        return BayesianEffect(
            business_kind=row.business_kind,
            sprint_id=SprintId(row.sprint_id),
            metric=row.metric,
            prior_mean=row.prior_mean,
            posterior_mean=row.posterior_mean,
            posterior_std=math.sqrt(max(row.posterior_variance, 0.0)),
            observation_count=row.observation_count,
            model_version=row.model_version,
        )
