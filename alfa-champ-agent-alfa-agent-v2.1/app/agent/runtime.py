from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Protocol, TypeVar

import httpx
from pydantic import BaseModel

from app.agent.contract import CONTRACT_HASH, PROTOCOL_VERSION, generated_schemas
from app.agent.registry import ActionRegistry, RegistryError
from app.agent.schemas import (
    MANDATORY_TOOLS,
    AgentStepTrace,
    AgentTask,
    CritiqueOutput,
    GoalDirection,
    PlanConstraints,
    PlanGoal,
    PlanOutput,
    ProposeOutput,
    ProposeStatus,
)
from app.industry import normalize_business_kind
from app.schemas import (
    BlockedCandidate,
    BusinessState,
    CandidateSpec,
    ConversationTurn,
    DecisionCard,
    DecisionMode,
    KnowledgeEvidence,
)

T = TypeVar("T", bound=BaseModel)

SYSTEM_PROMPTS = {
    AgentTask.PLAN: (
        "Ты планировщик Alfa Agent. Работай только с агрегированными фактами. "
        "Не вычисляй прогноз, вероятность или рейтинг. Критические инструменты обязательны. "
        "Верни только JSON по схеме, без markdown и скрытых рассуждений."
    ),
    AgentTask.PROPOSE: (
        "Ты policy Alfa Agent. Предлагай не более трёх действий только из server shortlist. "
        "Не считай деньги или вероятности и не меняй hard constraints. "
        "Верни только JSON по схеме."
    ),
    AgentTask.CRITIQUE_AND_EXPLAIN: (
        "Ты объясняющий слой Alfa Agent. Победитель, числа и hard rules уже рассчитаны backend. "
        "Не меняй выбранное действие и не придумывай числа. Верни только JSON по схеме."
    ),
}


class AgentProviderError(RuntimeError):
    pass


class StructuredAgentProvider(Protocol):
    name: str

    def complete(self, task: AgentTask, payload: dict[str, Any], model: type[T]) -> T: ...

    def readiness(self) -> tuple[bool, str, str]: ...


class DisabledAgentProvider:
    name = "disabled"

    def complete(self, task: AgentTask, payload: dict[str, Any], model: type[T]) -> T:
        del task, payload, model
        raise AgentProviderError("Neural provider is disabled; deterministic fallback is active")

    def readiness(self) -> tuple[bool, str, str]:
        return False, "NOT_INSTALLED", "Ожидается проверенный RETURN_TO_OWNER.zip"


class LlamaCppAgentProvider:
    name = "llama_cpp"

    def __init__(self, base_url: str, model_name: str, timeout_seconds: float):
        self.base_url = base_url.rstrip("/")
        self.model_name = model_name
        self.timeout_seconds = timeout_seconds

    def complete(self, task: AgentTask, payload: dict[str, Any], model: type[T]) -> T:
        schema_name = {
            AgentTask.PLAN: "plan",
            AgentTask.PROPOSE: "propose",
            AgentTask.CRITIQUE_AND_EXPLAIN: "critique",
        }[task]
        body = {
            "model": self.model_name,
            "temperature": 0,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPTS[task]},
                {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
            ],
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": f"alfa_agent_{schema_name}",
                    "strict": True,
                    "schema": generated_schemas()[schema_name],
                },
            },
        }
        try:
            response = httpx.post(
                f"{self.base_url}/v1/chat/completions",
                json=body,
                timeout=self.timeout_seconds,
            )
            response.raise_for_status()
            content = response.json()["choices"][0]["message"]["content"]
            return model.model_validate_json(content)
        except Exception as exc:
            raise AgentProviderError(f"llama.cpp structured call failed: {exc}") from exc

    def readiness(self) -> tuple[bool, str, str]:
        try:
            response = httpx.get(f"{self.base_url}/health", timeout=2.0)
            if response.status_code < 400:
                return True, "PASS", "llama.cpp endpoint отвечает"
        except Exception:
            pass
        return False, "UNAVAILABLE", "llama.cpp endpoint недоступен; используется fallback"


class LocalPeftAgentProvider:
    name = "local_peft"

    def __init__(
        self,
        base_model: str,
        base_revision: str,
        adapter_path: str,
        runtime_manifest_path: str,
    ):
        self.base_model = base_model
        self.base_revision = base_revision
        self.adapter_path = Path(adapter_path)
        self.runtime_manifest_path = Path(runtime_manifest_path)
        self._model: Any | None = None
        self._tokenizer: Any | None = None

    def _validated_manifest(self) -> dict[str, Any]:
        if not self.runtime_manifest_path.exists():
            raise AgentProviderError("runtime_manifest.json not found; install adapter first")
        manifest = json.loads(self.runtime_manifest_path.read_text(encoding="utf-8"))
        expected = {
            "protocol_version": PROTOCOL_VERSION,
            "contract_hash": CONTRACT_HASH,
            "base_model": self.base_model,
            "base_model_revision": self.base_revision,
            "release_status": "PASS",
        }
        mismatches = {
            key: (manifest.get(key), value)
            for key, value in expected.items()
            if manifest.get(key) != value
        }
        if mismatches:
            raise AgentProviderError(f"Adapter manifest is incompatible: {mismatches}")
        if not (self.adapter_path / "adapter_config.json").exists():
            raise AgentProviderError("adapter_config.json not found")
        return manifest

    def _load(self) -> tuple[Any, Any, Any]:
        self._validated_manifest()
        try:
            import torch
            from peft import PeftModel
            from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig
        except ImportError as exc:
            raise AgentProviderError(
                "Install requirements-agent-runtime.txt for Qwen3 PEFT runtime"
            ) from exc
        if self._model is None or self._tokenizer is None:
            tokenizer = AutoTokenizer.from_pretrained(
                self.base_model,
                revision=self.base_revision,
                local_files_only=False,
            )
            kwargs: dict[str, Any] = {"revision": self.base_revision, "device_map": "auto"}
            if torch.cuda.is_available():
                kwargs["quantization_config"] = BitsAndBytesConfig(
                    load_in_4bit=True,
                    bnb_4bit_quant_type="nf4",
                    bnb_4bit_use_double_quant=True,
                    bnb_4bit_compute_dtype=torch.float16,
                )
            else:
                kwargs["torch_dtype"] = torch.float32
            base = AutoModelForCausalLM.from_pretrained(self.base_model, **kwargs)
            model = PeftModel.from_pretrained(base, str(self.adapter_path), local_files_only=True)
            model.eval()
            self._tokenizer = tokenizer
            self._model = model
        return self._model, self._tokenizer, torch

    def complete(self, task: AgentTask, payload: dict[str, Any], model: type[T]) -> T:
        loaded, tokenizer, torch = self._load()
        messages = [
            {"role": "system", "content": SYSTEM_PROMPTS[task]},
            {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
        ]
        prompt = tokenizer.apply_chat_template(
            messages,
            tokenize=False,
            add_generation_prompt=True,
        )
        tokens = tokenizer(prompt, return_tensors="pt").to(loaded.device)
        with torch.inference_mode():
            output = loaded.generate(
                **tokens,
                max_new_tokens=900,
                do_sample=False,
                pad_token_id=tokenizer.pad_token_id,
                eos_token_id=tokenizer.eos_token_id,
            )
        text = tokenizer.decode(
            output[0][tokens["input_ids"].shape[1] :],
            skip_special_tokens=True,
        )
        try:
            return model.model_validate_json(_extract_json_object(text))
        except Exception as exc:
            raise AgentProviderError(f"PEFT output failed schema validation: {exc}") from exc

    def readiness(self) -> tuple[bool, str, str]:
        try:
            manifest = self._validated_manifest()
            return True, str(manifest["release_status"]), "Проверенный PEFT-адаптер установлен"
        except Exception as exc:
            return False, "NOT_INSTALLED", str(exc)


def _extract_json_object(text: str) -> str:
    start = text.find("{")
    if start < 0:
        raise ValueError("JSON object not found")
    depth = 0
    in_string = False
    escaped = False
    for index in range(start, len(text)):
        char = text[index]
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return text[start : index + 1]
    raise ValueError("Unclosed JSON object")


class DecisionAgentRuntime:
    def __init__(self, provider: StructuredAgentProvider, registry: ActionRegistry):
        self.provider = provider
        self.registry = registry
        self.last_error: str | None = None

    def plan(
        self,
        state: BusinessState,
        request: str,
        limits: Any,
        conversation_context: list[ConversationTurn] | None = None,
    ) -> tuple[PlanOutput, AgentStepTrace]:
        payload = {
            "protocol_version": PROTOCOL_VERSION,
            "contract_hash": CONTRACT_HASH,
            "task": AgentTask.PLAN.value,
            "request": request,
            "conversation_context": [
                item.model_dump(mode="json") for item in (conversation_context or [])
            ],
            "business_state": self.compact_state(state),
            "hard_constraints": {
                "max_budget": limits.max_budget,
                "max_loss": limits.max_loss,
                "min_cash_reserve": limits.min_cash_reserve,
            },
            "mandatory_tools": MANDATORY_TOOLS,
        }
        try:
            plan = self.provider.complete(AgentTask.PLAN, payload, PlanOutput)
            self._validate_plan(plan, state, limits)
            self.last_error = None
            return plan, AgentStepTrace(
                task=AgentTask.PLAN,
                provider=self.provider.name,
                status="OK",
                summary=plan.problem_summary,
            )
        except Exception as exc:
            self.last_error = f"{type(exc).__name__}: {exc}"
            plan = self._fallback_plan(state, request, limits)
            return plan, AgentStepTrace(
                task=AgentTask.PLAN,
                provider="deterministic",
                status="FALLBACK",
                summary="План построен детерминированно; neural provider недоступен.",
            )

    def propose(
        self,
        state: BusinessState,
        request: str,
        mode: DecisionMode,
        plan: PlanOutput,
        evidence: list[KnowledgeEvidence],
        fallback_specs: list[CandidateSpec],
        conversation_context: list[ConversationTurn] | None = None,
    ) -> tuple[list[CandidateSpec], str | None, AgentStepTrace]:
        evidence_payload = [
            {
                "evidence_id": item.document_id,
                "title": item.title,
                "excerpt": item.excerpt,
                "source_type": item.source_type,
                "relevance_score": item.relevance_score,
                "confidence": item.confidence,
            }
            for item in evidence[:5]
        ]
        payload = {
            "protocol_version": PROTOCOL_VERSION,
            "contract_hash": CONTRACT_HASH,
            "task": AgentTask.PROPOSE.value,
            "mode": mode.value,
            "request": request,
            "conversation_context": [
                item.model_dump(mode="json") for item in (conversation_context or [])
            ],
            "plan": plan.model_dump(
                mode="json",
                exclude={"protocol_version", "task", "required_tools"},
                exclude_defaults=True,
            ),
            "business_state": self.compact_state(state),
            "evidence": evidence_payload,
            "action_registry": self.registry.prompt_shortlist(
                state.business_kind,
                {goal.metric_id for goal in plan.goals},
            ),
        }
        try:
            output = self.provider.complete(AgentTask.PROPOSE, payload, ProposeOutput)
            if output.status != ProposeStatus.READY:
                return [], output.clarifying_question, AgentStepTrace(
                    task=AgentTask.PROPOSE,
                    provider=self.provider.name,
                    status="NEEDS_DATA",
                    summary=output.clarifying_question or "Нужны дополнительные данные.",
                )
            known_evidence = {item["evidence_id"] for item in evidence_payload}
            compiled: list[CandidateSpec] = []
            for candidate in output.candidates:
                if not set(candidate.evidence_ids).issubset(known_evidence):
                    raise RegistryError("Candidate references unknown evidence")
                if candidate.budget > plan.constraints.max_budget:
                    raise RegistryError("Candidate exceeds plan max_budget")
                if candidate.duration_days > plan.constraints.max_duration_days:
                    raise RegistryError("Candidate exceeds plan max_duration_days")
                compiled.append(self.registry.compile(candidate, state.business_kind))
            if not compiled:
                raise RegistryError("READY response compiled to zero candidates")
            return compiled, None, AgentStepTrace(
                task=AgentTask.PROPOSE,
                provider=self.provider.name,
                status="OK",
                summary=f"Скомпилировано безопасных кандидатов: {len(compiled)}.",
            )
        except Exception as exc:
            self.last_error = f"{type(exc).__name__}: {exc}"
            safe_specs: list[CandidateSpec] = []
            for spec in fallback_specs:
                try:
                    safe_specs.append(self.registry.validate_spec(spec, state.business_kind))
                except RegistryError:
                    continue
            question = None
            status = "FALLBACK"
            if not safe_specs:
                status = "NEEDS_DATA"
                question = (
                    "Уточните, какое действие хотите проверить, бюджет и срок теста — "
                    "агент не будет подставлять неподходящую отраслевую механику."
                )
            return safe_specs, question, AgentStepTrace(
                task=AgentTask.PROPOSE,
                provider="deterministic",
                status=status,
                summary=(
                    "Использован проверяемый отраслевой fallback."
                    if safe_specs
                    else "Безопасных кандидатов нет; запрошено уточнение."
                ),
            )

    def explain(
        self,
        cards: list[DecisionCard],
        blocked: list[BlockedCandidate],
    ) -> tuple[CritiqueOutput | None, AgentStepTrace]:
        if not cards:
            return None, AgentStepTrace(
                task=AgentTask.CRITIQUE_AND_EXPLAIN,
                provider="deterministic",
                status="NEEDS_DATA",
                summary="Нет одобренного кандидата для объяснения.",
            )
        winner = cards[0]
        definition = self.registry.get(winner.sprint_id.value)
        payload = {
            "protocol_version": PROTOCOL_VERSION,
            "contract_hash": CONTRACT_HASH,
            "task": AgentTask.CRITIQUE_AND_EXPLAIN.value,
            "rule": (
                "Copy selected_action_id and all numeric results; "
                "never alter backend decisions."
            ),
            "evaluated_result": {
                "selected_action_id": winner.sprint_id.value,
                "recommendation_type": definition.recommendation_type.value,
                "selected_rank_score": winner.rank_score,
                "simulation": winner.simulation.model_dump(mode="json"),
                "display": {
                    "success_probability_pct": f"{winner.kpi_success_probability:.1%}",
                    "p10_rub": f"{winner.p10:+.0f}",
                    "p50_rub": f"{winner.p50:+.0f}",
                    "p90_rub": f"{winner.p90:+.0f}",
                    "cvar10_rub": f"{winner.cvar10_loss:.0f}",
                    "rank_score": f"{winner.rank_score:.3f}",
                },
                "alternative_actions": [
                    {
                        "action_id": item.sprint_id.value,
                        "rank_score": item.rank_score,
                        "expected_profit_delta": item.expected_financial_effect,
                        "success_probability": item.kpi_success_probability,
                    }
                    for item in cards[1:]
                ],
                "blocked_actions": [item.model_dump(mode="json") for item in blocked],
            },
        }
        try:
            output = self.provider.complete(
                AgentTask.CRITIQUE_AND_EXPLAIN,
                payload,
                CritiqueOutput,
            )
            if output.selected_action_id != winner.sprint_id.value:
                raise AgentProviderError("Explanation changed backend winner")
            if output.recommendation_type != definition.recommendation_type:
                raise AgentProviderError("Explanation changed recommendation type")
            return output, AgentStepTrace(
                task=AgentTask.CRITIQUE_AND_EXPLAIN,
                provider=self.provider.name,
                status="OK",
                summary="Рекомендация объяснена без изменения решения backend.",
            )
        except Exception as exc:
            self.last_error = f"{type(exc).__name__}: {exc}"
            return None, AgentStepTrace(
                task=AgentTask.CRITIQUE_AND_EXPLAIN,
                provider="deterministic",
                status="FALLBACK",
                summary="Использовано детерминированное объяснение решения.",
            )

    @staticmethod
    def compact_state(state: BusinessState) -> dict[str, Any]:
        common = (
            "payment_volume",
            "revenue",
            "transaction_count",
            "average_ticket",
            "repeat_rate",
            "refund_rate",
            "gross_margin",
            "contribution_margin",
            "utilization",
            "cash_balance",
            "runway_days",
            "morning_utilization",
            "peer_gap",
            "data_coverage",
        )
        metrics = {name: getattr(state, name).value for name in common}
        metrics.update({name: metric.value for name, metric in state.industry_metrics.items()})
        return {
            "industry": normalize_business_kind(state.business_kind),
            "metrics": metrics,
            "missing_fields": state.missing_fields,
        }

    @staticmethod
    def _validate_plan(plan: PlanOutput, state: BusinessState, limits: Any) -> None:
        if plan.industry != normalize_business_kind(state.business_kind):
            raise AgentProviderError("PLAN changed industry")
        if set(plan.required_tools) != set(MANDATORY_TOOLS):
            raise AgentProviderError("PLAN omitted a mandatory tool")
        if plan.constraints.max_budget > limits.max_budget:
            raise AgentProviderError("PLAN loosened max_budget")
        if plan.constraints.max_loss > limits.max_loss:
            raise AgentProviderError("PLAN loosened max_loss")
        if plan.constraints.min_cash_reserve < limits.min_cash_reserve:
            raise AgentProviderError("PLAN lowered min_cash_reserve")

    def _fallback_plan(self, state: BusinessState, request: str, limits: Any) -> PlanOutput:
        text = request.lower().replace("ё", "е")
        intent, metric, direction = "IMPROVE_PROFIT", "contribution_margin", GoalDirection.UP
        if re.search(r"повтор|вернут|лояль", text):
            intent, metric = "INCREASE_REPEAT", "repeat_rate"
        elif re.search(r"реклам|трафик|клиент", text):
            intent, metric = "TEST_ACQUISITION", "new_transactions"
        elif re.search(r"списан|отход", text):
            intent, metric, direction = "REDUCE_WASTE", "waste_rate", GoalDirection.DOWN
        elif re.search(r"остат|склад|оборач", text):
            intent, metric = "IMPROVE_INVENTORY", "inventory_turnover"
        elif re.search(r"неяв|не приш", text):
            intent, metric, direction = "REDUCE_NO_SHOW", "no_show_rate", GoalDirection.DOWN
        return PlanOutput(
            industry=normalize_business_kind(state.business_kind),
            intent=intent,
            problem_summary=(
                "Нужно проверить запрос как ограниченный отраслевой "
                f"эксперимент: {request}"
            ),
            goals=[
                PlanGoal(
                    metric_id=metric,
                    direction=direction,
                    minimum_delta=-0.02 if direction == GoalDirection.DOWN else 0.05,
                    reason="Это измеримый KPI пользовательской задачи.",
                )
            ],
            constraints=PlanConstraints(
                max_budget=limits.max_budget,
                max_loss=limits.max_loss,
                min_cash_reserve=limits.min_cash_reserve,
                max_duration_days=30,
                reversible_only=True,
            ),
            required_tools=MANDATORY_TOOLS,
            missing_information=list(state.missing_fields),
        )
