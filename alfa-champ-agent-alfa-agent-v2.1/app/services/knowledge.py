from __future__ import annotations

import hashlib
import math
import re
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import KnowledgeDocument
from app.schemas import BusinessState, KnowledgeEvidence, SprintId

TOKEN_RE = re.compile(r"[a-zа-яё0-9]+", re.IGNORECASE)
KNOWLEDGE_PATH = Path(__file__).parents[1] / "data" / "knowledge_base.yaml"
KIND_ALIASES = {"coffee_shop": "horeca", "cafe": "horeca"}


class StableHashEmbedder:
    """Dependency-free, reproducible lexical embeddings for the MVP corpus."""

    version = "stable-hash-words-and-trigrams-v1"

    def __init__(self, dimensions: int = 256):
        self.dimensions = dimensions

    def encode(self, text: str) -> list[float]:
        normalized = text.lower().replace("ё", "е")
        tokens = TOKEN_RE.findall(normalized)
        features: list[tuple[str, float]] = [(token, 1.0) for token in tokens]
        for token in tokens:
            if len(token) >= 5:
                features.extend(
                    (f"#{token[index : index + 3]}", 0.35) for index in range(len(token) - 2)
                )

        vector = [0.0] * self.dimensions
        for feature, weight in features:
            digest = hashlib.blake2b(feature.encode("utf-8"), digest_size=8).digest()
            index = int.from_bytes(digest[:4], "big") % self.dimensions
            sign = 1.0 if digest[4] & 1 else -1.0
            vector[index] += sign * weight

        norm = math.sqrt(sum(value * value for value in vector))
        if norm:
            vector = [round(value / norm, 8) for value in vector]
        return vector


class KnowledgeService:
    def __init__(self, dimensions: int = 256, top_k: int = 5):
        self.embedder = StableHashEmbedder(dimensions)
        self.top_k = top_k

    def seed(self, session: Session, path: Path = KNOWLEDGE_PATH) -> int:
        raw: list[dict[str, Any]] = yaml.safe_load(path.read_text(encoding="utf-8"))
        count = 0
        for item in raw:
            searchable = " ".join(
                [
                    str(item["title"]),
                    str(item["content"]),
                    " ".join(str(value) for value in item.get("keywords", [])),
                ]
            )
            row = session.get(KnowledgeDocument, item["id"])
            values = {
                "business_kind": item["business_kind"],
                "sprint_id": item.get("sprint_id"),
                "title": item["title"],
                "content": item["content"],
                "keywords": list(item.get("keywords", [])),
                "source_name": item["source_name"],
                "source_type": item["source_type"],
                "confidence": float(item["confidence"]),
                "embedding": self.embedder.encode(searchable),
                "embedding_model": self.embedder.version,
                "active": True,
            }
            if row is None:
                session.add(KnowledgeDocument(id=item["id"], **values))
            else:
                for key, value in values.items():
                    setattr(row, key, value)
            count += 1
        session.flush()
        return count

    def search(
        self,
        session: Session,
        query: str,
        *,
        business_kind: str,
        state: BusinessState | None = None,
        top_k: int | None = None,
    ) -> list[KnowledgeEvidence]:
        normalized_kind = KIND_ALIASES.get(business_kind, business_kind)
        context = [query, normalized_kind]
        if state is not None:
            context.extend(
                [
                    f"repeat rate {float(state.repeat_rate.value or 0):.3f}",
                    f"peer gap {float(state.peer_gap.value or 0):.3f}",
                    f"contribution margin {float(state.contribution_margin.value or 0):.3f}",
                    f"morning utilization {float(state.morning_utilization.value or 0):.3f}",
                    " ".join(state.missing_fields),
                ]
            )
        query_vector = self.embedder.encode(" ".join(context))
        sprint_hint = self._sprint_hint(query)

        rows = list(
            session.scalars(
                select(KnowledgeDocument).where(
                    KnowledgeDocument.active.is_(True),
                    KnowledgeDocument.business_kind.in_(["all", normalized_kind]),
                )
            )
        )
        scored: list[tuple[float, KnowledgeDocument]] = []
        for row in rows:
            similarity = self._cosine(query_vector, list(row.embedding))
            if row.business_kind == normalized_kind:
                similarity += 0.04
            if sprint_hint is not None and row.sprint_id == sprint_hint.value:
                similarity += 0.18
            score = max(0.0, min(1.0, similarity))
            scored.append((score, row))

        scored.sort(key=lambda item: (item[0], item[1].confidence), reverse=True)
        limit = top_k or self.top_k
        relevant = [item for item in scored if item[0] >= 0.02]
        selected = (relevant or scored[:1])[:limit]
        return [self._evidence(row, score) for score, row in selected]

    @staticmethod
    def _cosine(left: list[float], right: list[float]) -> float:
        if not left or not right or len(left) != len(right):
            return 0.0
        return sum(a * b for a, b in zip(left, right, strict=True))

    @staticmethod
    def _sprint_hint(query: str) -> SprintId | None:
        text = query.lower().replace("ё", "е")
        mappings = (
            (SprintId.NO_ACTION, ("ничего не", "без изменений")),
            (SprintId.REPEAT_BONUS, ("повтор", "бонус", "удержан")),
            (SprintId.MICRO_AD_TEST, ("реклам", "трафик", "cpc", "лид")),
            (SprintId.PRODUCT_BUNDLE, ("набор", "комплект", "комбо", "upsell")),
            (SprintId.OPENING_HOURS_CHANGE, ("часы", "график", "смена", "откры")),
            (SprintId.PRICE_CHANGE, ("цена", "повыс", "сниз")),
            (SprintId.MORNING_DISCOUNT, ("скид", "утро", "слабые часы")),
        )
        for sprint_id, tokens in mappings:
            if any(token in text for token in tokens):
                return sprint_id
        return None

    @staticmethod
    def _evidence(row: KnowledgeDocument, score: float) -> KnowledgeEvidence:
        excerpt = " ".join(row.content.split())
        if len(excerpt) > 260:
            excerpt = f"{excerpt[:257].rstrip()}…"
        return KnowledgeEvidence(
            document_id=row.id,
            title=row.title,
            excerpt=excerpt,
            source_name=row.source_name,
            source_type=row.source_type,
            sprint_id=SprintId(row.sprint_id) if row.sprint_id else None,
            relevance_score=round(score, 6),
            confidence=row.confidence,
        )
