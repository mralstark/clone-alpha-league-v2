from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.industry import normalize_business_kind
from app.models import (
    Business,
    CollaborationResponse,
    Experiment,
    Story,
    StoryView,
)
from app.schemas import (
    CollaborationResponseCreate,
    CollaborationResponseResult,
    StoryCreate,
    StoryListResponse,
    StoryResponse,
    StoryType,
    StoryViewResponse,
)


class StoryNotFoundError(LookupError):
    pass


class StoryValidationError(ValueError):
    pass


class StoryService:
    def seed(self, session: Session) -> None:
        now = datetime.now(UTC)
        rows = [
            {
                "id": "story_horeca_insight_01",
                "business_kind": "horeca",
                "story_type": StoryType.INSIGHT.value,
                "title": "Слабые часы — не повод скидка всем",
                "eyebrow": "ИНСАЙТ ДЛЯ HORECA",
                "body": (
                    "Тестируйте отдельный оффер только в часы свободной мощности "
                    "и следите за маржинальной прибылью, а не только за выручкой."
                ),
                "author_name": "Альфа ИИ",
                "emoji": "☕",
                "palette": "purple",
                "cta_label": "Смоделировать",
                "cta_action": "OPEN_ASSISTANT",
                "payload": {"prompt": "Как прибыльно загрузить слабые часы?"},
                "priority": 80,
            },
            {
                "id": "story_ecommerce_insight_01",
                "business_kind": "ecommerce",
                "story_type": StoryType.INSIGHT.value,
                "title": "ROAS без маржи может обмануть",
                "eyebrow": "ИНСАЙТ ДЛЯ E-COMMERCE",
                "body": (
                    "Рост заказов не считается успехом, если CAC, возвраты и скидка "
                    "съедают маржинальную прибыль."
                ),
                "author_name": "Альфа ИИ",
                "emoji": "🛒",
                "palette": "purple",
                "cta_label": "Проверить рекламу",
                "cta_action": "OPEN_ASSISTANT",
                "payload": {"prompt": "Проверь микротест платного трафика"},
                "priority": 80,
            },
            {
                "id": "story_beauty_insight_01",
                "business_kind": "beauty",
                "story_type": StoryType.INSIGHT.value,
                "title": "Свободное окно нельзя вернуть",
                "eyebrow": "ИНСАЙТ ДЛЯ BEAUTY",
                "body": (
                    "При оценке акции учитывайте загрузку мастеров, повторную запись "
                    "и неявки — одна выручка скрывает реальный эффект."
                ),
                "author_name": "Альфа ИИ",
                "emoji": "✂️",
                "palette": "purple",
                "cta_label": "Заполнить окна",
                "cta_action": "OPEN_ASSISTANT",
                "payload": {"prompt": "Как заполнить свободные окна мастеров?"},
                "priority": 80,
            },
            {
                "id": "story_collab_horeca_01",
                "business_kind": "horeca",
                "story_type": StoryType.COLLABORATION.value,
                "title": "Пекарня ищет кофейню для утреннего комбо",
                "eyebrow": "ИЩУ КОЛЛАБОРАЦИЮ",
                "body": (
                    "Baker Street предлагает круассаны по партнёрской цене и ищет "
                    "кофейню для теста общего комбо на 14 дней."
                ),
                "author_name": "Baker Street",
                "emoji": "🥐",
                "palette": "orange",
                "cta_label": "Откликнуться",
                "cta_action": "RESPOND_COLLAB",
                "payload": {
                    "offer": "круассаны и совместный контент",
                    "looking_for": "кофейню с утренним трафиком",
                    "target_kinds": ["horeca"],
                },
                "priority": 100,
            },
            {
                "id": "story_collab_ecommerce_01",
                "business_kind": "ecommerce",
                "story_type": StoryType.COLLABORATION.value,
                "title": "Контент-студия ищет магазин для кейса",
                "eyebrow": "ИЩУ КОЛЛАБОРАЦИЮ",
                "body": (
                    "FrameLab готовит 10 коротких роликов за себестоимость в обмен "
                    "на публичный кейс по росту конверсии."
                ),
                "author_name": "FrameLab",
                "emoji": "🎬",
                "palette": "orange",
                "cta_label": "Откликнуться",
                "cta_action": "RESPOND_COLLAB",
                "payload": {
                    "offer": "10 коротких товарных видео",
                    "looking_for": "интернет-магазин с аналитикой конверсии",
                    "target_kinds": ["ecommerce"],
                },
                "priority": 100,
            },
            {
                "id": "story_collab_beauty_01",
                "business_kind": "beauty",
                "story_type": StoryType.COLLABORATION.value,
                "title": "Фотограф ищет салон для beauty-дня",
                "eyebrow": "ИЩУ КОЛЛАБОРАЦИЮ",
                "body": (
                    "Фотограф и визажист ищут салон для общего дня контента "
                    "и взаимного привлечения клиентов."
                ),
                "author_name": "Mira Photo",
                "emoji": "📸",
                "palette": "orange",
                "cta_label": "Откликнуться",
                "cta_action": "RESPOND_COLLAB",
                "payload": {
                    "offer": "съёмка и готовые материалы",
                    "looking_for": "салон с двумя свободными рабочими местами",
                    "target_kinds": ["beauty"],
                },
                "priority": 100,
            },
            {
                "id": "story_alfa_offer_01",
                "business_kind": "all",
                "story_type": StoryType.OFFER.value,
                "title": "Получите баллы за первый контролируемый тест",
                "eyebrow": "МИССИЯ АЛЬФА-ЛИГИ",
                "body": (
                    "Подготовьте эксперимент, сохраните контрольную группу и "
                    "зафиксируйте итог — Лига начислит 25 баллов."
                ),
                "author_name": "Альфа-Лига",
                "emoji": "🏆",
                "palette": "red",
                "cta_label": "Начать моделирование",
                "cta_action": "OPEN_ASSISTANT",
                "payload": {},
                "priority": 60,
            },
        ]
        for raw in rows:
            if session.get(Story, raw["id"]) is None:
                session.add(
                    Story(
                        **raw,
                        audience="PUBLIC",
                        active=True,
                        expires_at=now + timedelta(days=180),
                    )
                )

    def list(
        self,
        session: Session,
        business_id: str,
        *,
        query: str | None = None,
        story_type: StoryType | None = None,
    ) -> StoryListResponse:
        business = session.get(Business, business_id)
        if business is None:
            raise StoryValidationError("Business not found")
        kind = normalize_business_kind(business.kind)
        now = datetime.now(UTC)
        stories = list(
            session.scalars(
                select(Story)
                .where(Story.active.is_(True))
                .order_by(Story.priority.desc(), Story.created_at.desc())
            )
        )
        visible = [
            item
            for item in stories
            if self._visible(item, business_id, kind, now)
            and (story_type is None or item.story_type == story_type.value)
            and self._matches(item, query)
        ]
        viewed = {
            row.story_id
            for row in session.scalars(
                select(StoryView).where(StoryView.business_id == business_id)
            )
        }
        responded = {
            row.story_id
            for row in session.scalars(
                select(CollaborationResponse).where(
                    CollaborationResponse.responder_business_id == business_id
                )
            )
        }
        return StoryListResponse(
            business_id=business_id,
            items=[
                self._response(
                    item,
                    viewed=item.id in viewed,
                    responded=item.id in responded,
                    is_own=item.owner_business_id == business_id,
                )
                for item in visible
            ],
        )

    def create_collaboration(
        self,
        session: Session,
        business_id: str,
        payload: StoryCreate,
    ) -> StoryResponse:
        business = session.get(Business, business_id)
        if business is None:
            raise StoryValidationError("Business not found")
        target_kinds = payload.target_kinds or ["horeca", "ecommerce", "beauty"]
        story = Story(
            id=f"story_{uuid4().hex}",
            owner_business_id=business_id,
            business_kind="all",
            audience="PUBLIC",
            story_type=StoryType.COLLABORATION.value,
            title=payload.title,
            eyebrow="ИЩУ КОЛЛАБОРАЦИЮ",
            body=payload.body,
            author_name=business.name,
            emoji="🤝",
            palette="orange",
            cta_label="Откликнуться",
            cta_action="RESPOND_COLLAB",
            payload={
                "offer": payload.offer,
                "looking_for": payload.looking_for,
                "target_kinds": target_kinds,
            },
            active=True,
            priority=110,
            expires_at=datetime.now(UTC) + timedelta(days=30),
        )
        session.add(story)
        session.commit()
        return self._response(story, viewed=False, responded=False, is_own=True)

    def mark_viewed(
        self,
        session: Session,
        story_id: str,
        business_id: str,
    ) -> StoryViewResponse:
        story = session.get(Story, story_id)
        if story is None:
            raise StoryNotFoundError(story_id)
        business = session.get(Business, business_id)
        if business is None:
            raise StoryValidationError("Business not found")
        existing = session.scalar(
            select(StoryView).where(
                StoryView.story_id == story_id,
                StoryView.business_id == business_id,
            )
        )
        if existing is None:
            session.add(
                StoryView(
                    id=f"view_{uuid4().hex}",
                    story_id=story_id,
                    business_id=business_id,
                )
            )
            session.commit()
        return StoryViewResponse(story_id=story_id, viewed=True)

    def respond(
        self,
        session: Session,
        story_id: str,
        business_id: str,
        payload: CollaborationResponseCreate,
    ) -> CollaborationResponseResult:
        story = session.get(Story, story_id)
        if story is None:
            raise StoryNotFoundError(story_id)
        if story.story_type != StoryType.COLLABORATION.value:
            raise StoryValidationError("Story is not a collaboration request")
        if story.owner_business_id == business_id:
            raise StoryValidationError("Нельзя откликнуться на собственный запрос")
        if session.get(Business, business_id) is None:
            raise StoryValidationError("Business not found")
        row = session.scalar(
            select(CollaborationResponse).where(
                CollaborationResponse.story_id == story_id,
                CollaborationResponse.responder_business_id == business_id,
            )
        )
        if row is None:
            row = CollaborationResponse(
                id=f"collab_{uuid4().hex}",
                story_id=story_id,
                responder_business_id=business_id,
                message=payload.message,
                status="SENT",
            )
            session.add(row)
        else:
            row.message = payload.message
            row.status = "SENT"
        session.commit()
        return CollaborationResponseResult(
            response_id=row.id,
            story_id=row.story_id,
            responder_business_id=row.responder_business_id,
            status=row.status,
            message=row.message,
            created_at=row.created_at,
        )

    def sync_experiment(
        self,
        session: Session,
        experiment: Experiment,
        *,
        title: str,
    ) -> None:
        story = session.scalar(select(Story).where(Story.related_experiment_id == experiment.id))
        status_copy = {
            "DRAFT": ("Подготовьте эксперимент", "Заполните чек-лист перед запуском."),
            "PREPARING": ("Эксперимент готовится", "Отметьте оставшиеся задачи в плане."),
            "READY": ("Эксперимент готов", "Проверьте паспорт теста и подтвердите запуск."),
            "RUNNING": ("Эксперимент идёт", "Следите за stop-loss и дождитесь окончания теста."),
            "COMPLETED": ("Итоги готовы", "Откройте вывод и следующее управленческое решение."),
            "STOPPED": ("Эксперимент остановлен", "Откройте причины и безопасный следующий шаг."),
        }
        headline, body = status_copy.get(experiment.status, status_copy["DRAFT"])
        payload = {"experiment_id": experiment.id, "status": experiment.status}
        if story is None:
            story = Story(
                id=f"story_exp_{experiment.id}",
                owner_business_id=experiment.business_id,
                related_experiment_id=experiment.id,
                business_kind=str(experiment.state_before.get("business_kind", "horeca")),
                audience="OWNER",
                story_type=StoryType.EXPERIMENT.value,
                title=f"{headline}: {title}",
                eyebrow="ВАШ ЭКСПЕРИМЕНТ",
                body=body,
                author_name="Альфа ИИ",
                emoji="🧪",
                palette="green",
                cta_label="Открыть эксперимент",
                cta_action="OPEN_EXPERIMENT",
                payload=payload,
                active=True,
                priority=130,
            )
            session.add(story)
        else:
            story.title = f"{headline}: {title}"
            story.body = body
            story.payload = payload
            story.updated_at = datetime.now(UTC)

    @staticmethod
    def _visible(story: Story, business_id: str, kind: str, now: datetime) -> bool:
        expires_at = story.expires_at
        if expires_at is not None and expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=UTC)
        if expires_at is not None and expires_at <= now:
            return False
        if story.audience == "OWNER":
            return story.owner_business_id == business_id
        target_kinds = list((story.payload or {}).get("target_kinds", []))
        target_match = not target_kinds or kind in target_kinds
        return story.business_kind in {"all", kind} and target_match

    @staticmethod
    def _matches(story: Story, query: str | None) -> bool:
        if not query:
            return True
        needle = query.casefold().strip()
        haystack = " ".join(
            [
                story.title,
                story.body,
                story.author_name,
                str((story.payload or {}).get("offer", "")),
                str((story.payload or {}).get("looking_for", "")),
            ]
        ).casefold()
        return needle in haystack

    @staticmethod
    def _response(
        story: Story,
        *,
        viewed: bool,
        responded: bool,
        is_own: bool,
    ) -> StoryResponse:
        return StoryResponse(
            story_id=story.id,
            story_type=story.story_type,
            title=story.title,
            eyebrow=story.eyebrow,
            body=story.body,
            author_name=story.author_name,
            business_kind=story.business_kind,
            emoji=story.emoji,
            palette=story.palette,
            cta_label=story.cta_label,
            cta_action=story.cta_action,
            payload=dict(story.payload),
            viewed=viewed,
            responded=responded,
            is_own=is_own,
            created_at=story.created_at,
            expires_at=story.expires_at,
        )
