from __future__ import annotations

import logging
from typing import Iterator

from app.integrations.tea.service import TeaChatToolOutcome, resolve_tea_tool_for_question
from app.services.rag_engine import RagEngine, get_rag_engine

logger = logging.getLogger(__name__)

_TOOL_START = "[TOOL_START]"
_TOOL_END = "[TOOL_END]"


class ChatOrchestrator:
    """RAG 问答 + TEA 只读/受控工具编排。"""

    def __init__(self, rag: RagEngine | None = None) -> None:
        self.rag = rag or get_rag_engine()

    def _resolve_tea(
        self, question: str, tenant_id: str, roles: list[str], *, prefetch_rag: bool
    ) -> tuple[TeaChatToolOutcome, list]:
        rag_sources: list = []
        if prefetch_rag:
            rag_sources = self.rag.retrieve_sources(question, tenant_id)
        outcome = resolve_tea_tool_for_question(
            question, tenant_id, roles, rag_sources=rag_sources
        )
        return outcome, rag_sources

    def _tea_context_from_outcome(self, outcome: TeaChatToolOutcome) -> str:
        if not outcome.result or not outcome.match:
            return ""
        block = f"【TEA · {outcome.match.label}】\n{outcome.result.text}\n"
        logger.info(
            "TEA tool %s ok=%s exit=%s",
            outcome.tool_name,
            outcome.result.ok,
            outcome.result.exit_code,
        )
        return block

    def chat(
        self, question: str, conversation_id: str, tenant_id: str, roles: list[str] | None = None
    ) -> tuple[str, list, str | None]:
        roles = roles or ["admin"]
        outcome, rag_sources = self._resolve_tea(
            question, tenant_id, roles, prefetch_rag=True
        )
        if outcome.refusal:
            return outcome.refusal, [], None
        tea_block = self._tea_context_from_outcome(outcome)
        if tea_block:
            answer, sources = self._chat_with_extra_context(
                question, conversation_id, tenant_id, tea_block, rag_sources
            )
            return answer, sources, outcome.tool_name
        answer, sources = self.rag.chat(question, conversation_id, tenant_id)
        return answer, sources, None

    def stream_chat(
        self, question: str, conversation_id: str, tenant_id: str, roles: list[str] | None = None
    ) -> Iterator[str | None]:
        roles = roles or ["admin"]
        outcome, rag_sources = self._resolve_tea(
            question, tenant_id, roles, prefetch_rag=True
        )
        if outcome.refusal:
            yield outcome.refusal
            return
        tea_block = self._tea_context_from_outcome(outcome)
        if outcome.tool_label:
            yield f"{_TOOL_START}{outcome.tool_label}"
        if tea_block:
            yield from self._stream_with_extra_context(
                question, conversation_id, tenant_id, tea_block, rag_sources
            )
            if outcome.tool_label:
                yield _TOOL_END
            return
        yield from self.rag.stream_chat(question, conversation_id, tenant_id)

    def _chat_with_extra_context(
        self,
        question: str,
        conversation_id: str,
        tenant_id: str,
        extra: str,
        prefetched_sources: list | None = None,
    ) -> tuple[str, list]:
        sources = prefetched_sources if prefetched_sources is not None else self.rag.retrieve_sources(
            question, tenant_id
        )
        settings = self.rag.settings_store.get()
        from app.services.retrieval.context_builder import build_context

        rag_ctx = build_context(sources, settings.max_context_chars)
        context = f"{extra}\n\n【知识库检索】\n{rag_ctx or '（无相关上下文）'}"
        history = self.rag._format_history(conversation_id, tenant_id)
        chain = self.rag._prompt | self.rag.llm
        answer = chain.invoke(
            {"context": context, "history": history, "question": question}
        ).content
        answer_text = str(answer)
        self.rag._append_memory(conversation_id, question, answer_text, tenant_id)
        return answer_text, sources

    def _stream_with_extra_context(
        self,
        question: str,
        conversation_id: str,
        tenant_id: str,
        extra: str,
        prefetched_sources: list | None = None,
    ) -> Iterator[str]:
        sources = prefetched_sources if prefetched_sources is not None else self.rag.retrieve_sources(
            question, tenant_id
        )
        settings = self.rag.settings_store.get()
        from app.services.retrieval.context_builder import build_context

        rag_ctx = build_context(sources, settings.max_context_chars)
        context = f"{extra}\n\n【知识库检索】\n{rag_ctx or '（无相关上下文）'}"
        history = self.rag._format_history(conversation_id, tenant_id)
        chain = self.rag._prompt | self.rag.llm
        full_answer = ""
        for chunk in chain.stream(
            {"context": context, "history": history, "question": question}
        ):
            text = chunk.content
            if text:
                full_answer += text
                yield text
        self.rag._append_memory(conversation_id, question, full_answer, tenant_id)


_orchestrator: ChatOrchestrator | None = None


def get_chat_orchestrator() -> ChatOrchestrator:
    global _orchestrator
    if _orchestrator is None:
        _orchestrator = ChatOrchestrator()
    return _orchestrator
