from __future__ import annotations

import dataclasses
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass

from app.core.config import get_settings
from app.core.logging import get_rag_pipeline_logger, redact_secrets
from app.db.models import Message
from app.services import citation_markers
from app.services.embeddings import get_embeddings
from app.services.llm import LLMProvider, collect_response, get_llm_provider
from app.services.monitoring import QuestionTimer, timed_rerank
from app.services.rag_retrieval import Intent, RetrievalContext, get_strategy
from app.services.rag_settings import RuntimeRagConfig, get_llm_connection, get_runtime_settings
from app.services.reranker import get_reranker
from app.services.vector_store import get_vector_store
from app.services.web_search import (
    WebResult,
    WebSearchError,
    format_web_context,
    get_web_search,
    should_search_web,
)

logger = get_rag_pipeline_logger()

_SYSTEM_PROMPT_TEMPLATE = (
    "You are a helpful assistant answering questions using the user's own documents. "
    "Use the retrieved context below if it's relevant; if it doesn't contain the answer, "
    "say so rather than guessing.\n\nContext:\n{context}"
)

_TRANSLATION_SYSTEM_PROMPT = (
    "You are a helpful translation assistant. Translate the user's message as "
    "requested, preserving meaning and tone. Do not add commentary."
)

_TITLE_SYSTEM_PROMPT = (
    "Summarize the exchange below as a conversation title. Respond with exactly one "
    "short sentence and nothing else - no quotes, no preamble, no multiple sentences."
)
_TITLE_MAX_LENGTH = 120

_CLASSIFY_AND_REWRITE_SYSTEM_PROMPT = (
    "You rewrite a user's latest question into a standalone search query for a "
    "document retrieval system, and classify its intent. Resolve pronouns and "
    "references using the conversation history if needed.\n\n"
    "Respond with exactly three lines and nothing else:\n"
    "INTENT: <one of: comparison, summary, definition, list, timeline, specific_fact, "
    "calculation, translation, procedure, general>\n"
    "ENTITIES: <comma-separated list of the things being compared - only for "
    "comparison intent, leave empty otherwise>\n"
    "QUERY: <the rewritten standalone query - for translation, this is still the "
    "original request, e.g. \"translate 'thank you' to French\">\n\n"
    "Intent definitions:\n"
    "comparison - asks how two or more things differ or are alike\n"
    "summary - asks for an overview of a document or topic\n"
    "definition - asks what a term or concept means\n"
    "list - asks to enumerate multiple items\n"
    "timeline - asks about chronological order or when things happened\n"
    "specific_fact - asks for one precise fact or value\n"
    "calculation - asks for a number that requires arithmetic on the source data\n"
    "translation - asks to translate text into another language\n"
    "procedure - asks how to do something, step by step\n"
    "general - anything else, or if you're unsure"
)

_COMPRESSION_SYSTEM_PROMPT = (
    "You are given several labeled document excerpts and a user's question. For "
    "each excerpt, extract only the sentences relevant to the question, verbatim "
    "- do not paraphrase, summarize, or add anything not in the original text. "
    "Keep each excerpt's label (everything in front of its text, such as "
    "[report.pdf] or [1] (report.pdf)) exactly as written before its kept "
    "sentences, and never put text from different excerpts under one label. Omit "
    "excerpts with nothing relevant entirely."
)

_REWRITE_HISTORY_TURNS = 4
_INTENT_VALUES = {intent.value for intent in Intent}


@dataclass(frozen=True)
class RewriteResult:
    query: str
    intent: Intent
    entities: list[str]


@dataclass(frozen=True)
class Citation:
    document: str
    page: int | None
    section: str | None
    score: float
    url: str | None = None  # set for web results; None for document citations
    page_label: str | None = None  # the page number printed in the book, when known
    # Document citations only: which document to open, and the retrieved text
    # the reader highlights on the page. The text is kept with the message, so
    # it still matches after the index is rebuilt.
    document_id: str | None = None
    passage: str | None = None
    # The number this passage had in the prompt, and whether the answer cited it.
    # `cited` stays None when the answer cited nothing: then nothing is known.
    ref: int | None = None
    cited: bool | None = None


def citation_to_dict(citation: Citation) -> dict[str, object]:
    """Fields that don't apply are left out: `url` only appears on web results,
    `document_id` and `passage` only on document ones, `ref` and `cited` only
    when passages were numbered and the answer cited some."""
    data = dataclasses.asdict(citation)
    for optional in ("url", "page_label", "document_id", "passage", "ref", "cited"):
        if data[optional] is None:
            del data[optional]
    return data


@dataclass(frozen=True)
class ChatResult:
    """The final item yielded by stream_chat_response() - citations plus
    which (provider, model) actually generated the answer, so the caller can
    stamp it onto the assistant's Message row."""

    citations: list[Citation]
    llm_provider: str
    llm_model: str


@dataclass(frozen=True)
class PipelineStage:
    """Yielded before a pipeline step starts real work, so the frontend can
    show what's actually happening during the gap before the first answer
    token arrives - which can be a genuinely long wait on CPU-only local
    inference, not just a generic spinner. `stage` is a stable key for the
    frontend to key off of; `label` is the human-readable text to show."""

    stage: str
    label: str


def _label(chunk: dict[str, object]) -> str:
    """What stands in front of a passage in the prompt: its citation number when
    it has one, and its file."""
    filename = chunk.get("filename", "unknown")
    return f"[{chunk['ref']}] ({filename})" if "ref" in chunk else f"[{filename}]"


def _join_raw_chunks(chunks: list[dict[str, object]]) -> str:
    return "\n\n".join(f"{_label(chunk)} {chunk.get('text', '')}" for chunk in chunks)


async def _collect(provider: LLMProvider, messages: list[dict[str, str]], runtime: RuntimeRagConfig) -> str:
    """Thin wrapper around collect_response() (services/llm) fixing the
    generation params to the platform default - used for the pipeline's
    non-streaming LLM calls (classify+rewrite, compression, title), which
    always use the platform default, same as they always use the
    platform-default provider/model - see stream_chat_response()'s
    docstring."""
    return await collect_response(
        provider,
        messages,
        temperature=runtime.llm_temperature,
        top_p=runtime.llm_top_p,
        max_tokens=runtime.llm_max_tokens,
    )


def _first_sentence(text: str, max_length: int = _TITLE_MAX_LENGTH) -> str:
    """Best-effort enforcement of "one sentence" in case the LLM ignores the
    instruction - truncates at the first sentence terminator, then falls back
    to a hard character cap."""
    cleaned = text.strip().strip('"').strip()
    for terminator in (". ", "! ", "? "):
        index = cleaned.find(terminator)
        if index != -1:
            cleaned = cleaned[: index + 1]
            break
    if len(cleaned) > max_length:
        cleaned = cleaned[: max_length - 1].rstrip() + "…"
    return cleaned


def _parse_classify_and_rewrite(raw: str, original_query: str) -> RewriteResult:
    intent = Intent.GENERAL
    entities: list[str] = []
    query: str | None = None

    for line in raw.splitlines():
        stripped = line.strip()
        upper = stripped.upper()
        if upper.startswith("INTENT:"):
            value = stripped.split(":", 1)[1].strip().lower()
            if value in _INTENT_VALUES:
                intent = Intent(value)
        elif upper.startswith("ENTITIES:"):
            value = stripped.split(":", 1)[1].strip()
            entities = [entity.strip() for entity in value.split(",") if entity.strip()]
        elif upper.startswith("QUERY:"):
            query = stripped.split(":", 1)[1].strip().strip('"')

    if not query:
        return RewriteResult(query=original_query, intent=Intent.GENERAL, entities=[])
    return RewriteResult(query=query, intent=intent, entities=entities)


def _history_messages(history: list[Message]) -> list[dict[str, str]]:
    """Earlier turns as the model sees them: past answers without their citation
    numbers, which referred to passages this turn doesn't have."""
    return [
        {
            "role": message.role,
            "content": citation_markers.strip_markers(message.content)
            if message.role == "assistant"
            else message.content,
        }
        for message in history
    ]


async def _classify_and_rewrite(query: str, history: list[Message], runtime: RuntimeRagConfig) -> RewriteResult:
    """Rewrites the query into a standalone search query and classifies its
    intent in one LLM call, using recent history so follow-ups ("what about
    its pricing?") resolve correctly. Never blocks retrieval: falls back to
    the original query with general intent on any failure or unparseable
    output.

    This LLM call always runs, even when runtime.enable_query_rewrite is
    False - intent classification is load-bearing for retrieval strategy
    selection below (see stream_chat_response()), so "disabled" can't mean
    "skip this call." It only means "discard the rewritten query text and
    search with the user's original wording instead" - not a latency
    saver, just a different search string."""
    recent_history = history[-_REWRITE_HISTORY_TURNS:]
    messages: list[dict[str, str]] = [
        {"role": "system", "content": _CLASSIFY_AND_REWRITE_SYSTEM_PROMPT}
    ]
    messages.extend(_history_messages(recent_history))
    messages.append(
        {"role": "user", "content": f"Classify and rewrite this question for search: {query}"}
    )

    logger.info("CLASSIFY+REWRITE request: history_turns_included=%d", len(recent_history))
    logger.debug("CLASSIFY+REWRITE messages sent to LLM: %r", messages)

    try:
        raw = await _collect(get_llm_provider(), messages, runtime)
    except Exception as exc:
        logger.warning(
            "CLASSIFY+REWRITE failed (%s: %s) - falling back to the original query, general intent",
            type(exc).__name__,
            redact_secrets(str(exc)),
        )
        return RewriteResult(query=query, intent=Intent.GENERAL, entities=[])

    logger.debug("CLASSIFY+REWRITE raw LLM output: %r", raw)
    result = _parse_classify_and_rewrite(raw, query)
    if not runtime.enable_query_rewrite:
        result = dataclasses.replace(result, query=query)
    logger.info("CLASSIFY+REWRITE result: intent=%s", result.intent.value)
    logger.debug("CLASSIFY+REWRITE queries: %r -> %r entities=%s", query, result.query, result.entities)
    return result


async def _compress_context(query: str, chunks: list[dict[str, object]], runtime: RuntimeRagConfig) -> str:
    """Extracts only the query-relevant parts of the final chunks via one
    batched LLM call, to cut noise before it reaches the answering LLM. Falls
    back to the raw concatenated chunks (the pre-compression behavior) if
    compression fails, returns nothing usable, or runtime.enable_context_
    compression is False - the disabled and the failed paths share the same
    _join_raw_chunks() fallback."""
    logger.info("CONTEXT COMPRESSION request: chunk_count=%d", len(chunks))
    logger.debug("CONTEXT COMPRESSION query: %r", query)

    if not chunks:
        logger.info("CONTEXT COMPRESSION skipped: no chunks")
        return ""

    raw_context = _join_raw_chunks(chunks)

    if not runtime.enable_context_compression:
        logger.info("CONTEXT COMPRESSION disabled - using raw chunks")
        return raw_context

    logger.debug("CONTEXT COMPRESSION raw context (pre-compression): %r", raw_context)

    messages = [
        {"role": "system", "content": _COMPRESSION_SYSTEM_PROMPT},
        {"role": "user", "content": f"Question: {query}\n\nExcerpts:\n{raw_context}"},
    ]
    try:
        compressed = await _collect(get_llm_provider(), messages, runtime)
    except Exception as exc:
        logger.warning(
            "CONTEXT COMPRESSION failed (%s: %s) - falling back to raw chunks",
            type(exc).__name__,
            redact_secrets(str(exc)),
        )
        return raw_context

    logger.debug("CONTEXT COMPRESSION raw LLM output: %r", compressed)
    compressed = compressed.strip()

    if not compressed:
        logger.warning("CONTEXT COMPRESSION returned empty output - falling back to raw chunks")
        return raw_context

    labels = [f"[{chunk['ref']}]" for chunk in chunks if "ref" in chunk]
    if labels and not any(label in compressed for label in labels):
        logger.warning("CONTEXT COMPRESSION dropped the passage numbers - falling back to raw chunks")
        return raw_context

    logger.info(
        "CONTEXT COMPRESSION result: %d chars -> %d chars", len(raw_context), len(compressed)
    )
    return compressed


def _join_section(chunks: list[dict[str, object]]) -> str:
    """Concatenates a section's chunks in order, dropping the paragraph the
    chunker repeats at the start of the next text chunk as overlap."""
    paragraphs: list[str] = []
    for chunk in chunks:
        parts = str(chunk.get("text", "")).split("\n\n")
        if paragraphs and parts and parts[0] == paragraphs[-1]:
            parts = parts[1:]
        paragraphs.extend(parts)
    return "\n\n".join(paragraphs)


async def _expand_to_sections(top_chunks: list[dict[str, object]]) -> list[dict[str, object]]:
    """Small chunks match well but answer poorly alone; the LLM gets more out of
    the whole section around the best ones. For the top few chunks that carry a
    parent_key, swap the chunk's text for its section's text when the section
    fits PARENT_CONTEXT_MAX_CHARS (a huge section stays as the focused chunk).
    A section is included once, at the rank of its best chunk, and lists the
    chunks it stands for under "members". Chunks without a parent_key (older
    documents, char/semantic chunking) pass through untouched, as do further
    chunks of a section that wasn't widened. Any failure falls back to the plain
    chunks."""
    settings = get_settings()
    if not settings.parent_context_enabled:
        return top_chunks
    expanded: list[dict[str, object]] = []
    sections: dict[tuple[object, object], list[dict[str, object]]] = {}  # widened ones -> members
    tried: set[tuple[object, object]] = set()
    widened = 0
    for chunk in top_chunks:
        key = (chunk.get("document_id"), chunk.get("parent_key"))
        if not chunk.get("parent_key"):
            expanded.append(chunk)
            continue
        if key in sections:
            sections[key].append(chunk)  # already in, via a better-ranked chunk
            continue
        if key in tried:
            expanded.append(chunk)
            continue
        tried.add(key)
        if widened >= settings.parent_context_max_chunks:
            expanded.append(chunk)
            continue
        widened += 1
        try:
            siblings = await get_vector_store().fetch_chunks_by_parent(str(key[0]), str(key[1]))
        except Exception as exc:
            logger.warning("PARENT CONTEXT fetch failed (%s) - keeping the chunk", type(exc).__name__)
            expanded.append(chunk)
            continue
        section_text = _join_section(siblings)
        if siblings and len(section_text) <= settings.parent_context_max_chars:
            sections[key] = [chunk]
            expanded.append({**chunk, "text": section_text, "members": sections[key]})
        else:
            expanded.append(chunk)
    logger.info("PARENT CONTEXT: %d chunk(s) -> %d context block(s)", len(top_chunks), len(expanded))
    return expanded


def _number_blocks(blocks: list[dict[str, object]]) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    """Numbers the prompt's passages from 1. Returns them, and the retrieved
    chunks behind them, each carrying its passage's number."""
    numbered = [{**block, "ref": ref} for ref, block in enumerate(blocks, start=1)]
    chunks = [
        {**member, "ref": block["ref"]}
        for block in numbered
        for member in block.get("members", [block])  # type: ignore[attr-defined]
    ]
    return numbered, chunks


def _build_citations(chunks: list[dict[str, object]]) -> list[Citation]:
    citations = [
        Citation(
            document=str(chunk.get("filename", "unknown")),
            page=chunk.get("page"),
            section=chunk.get("section"),
            score=round(float(chunk.get("score", 0.0)), 4),
            page_label=chunk.get("page_label") or None,
            document_id=str(chunk["document_id"]) if chunk.get("document_id") else None,
            passage=str(chunk["text"]) if chunk.get("text") else None,
            ref=chunk.get("ref"),  # type: ignore[arg-type]
        )
        for chunk in chunks
    ]
    logger.info("CITATIONS built: %d", len(citations))
    logger.debug(
        "CITATIONS detail: %s",
        [{key: value for key, value in citation.__dict__.items() if key != "passage"} for citation in citations],
    )
    return citations


async def stream_chat_response(
    workspace_id: str,
    conversation_id: str,
    query: str,
    history: list[Message],
    llm_provider: str | None = None,
    llm_model: str | None = None,
) -> AsyncIterator[str | ChatResult | PipelineStage]:
    """llm_provider/llm_model override the conversation's answering model
    (see Conversation.llm_provider/llm_model) - omit both to use the
    platform default. Only the final answer-generation call below honors
    this override; the internal pipeline steps (query rewriting, context
    compression) deliberately always use the platform default, since they're
    plumbing the user never sees as "the model," not the chat experience
    itself.

    Every question is recorded for the Monitoring dashboard, whether it is
    answered or fails."""
    timer = QuestionTimer(conversation_id=conversation_id, workspace_id=workspace_id)
    error: str | None = "The answer was interrupted before it finished"
    try:
        async for item in _answer(
            timer, workspace_id, conversation_id, query, history, llm_provider, llm_model
        ):
            if isinstance(item, str):
                timer.token()
            elif isinstance(item, ChatResult):
                timer.retrieved = len(item.citations)
                timer.cited = sum(1 for citation in item.citations if citation.cited)
                error = None
            yield item
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"
        raise
    finally:
        timer.finish(error)


async def _answer(
    timer: QuestionTimer,
    workspace_id: str,
    conversation_id: str,
    query: str,
    history: list[Message],
    llm_provider: str | None,
    llm_model: str | None,
) -> AsyncIterator[str | ChatResult | PipelineStage]:
    runtime = get_runtime_settings()
    # The conversation's own model counts only while it is still an active,
    # registered one; otherwise the platform default answers.
    connection = None
    if llm_provider and llm_model:
        connection = await get_llm_connection(llm_provider, llm_model)
    if connection is None:
        if llm_provider or llm_model:
            logger.warning(
                "Model %s/%s isn't available - using the platform default", llm_provider, llm_model
            )
        llm_provider = llm_model = None
    timer.llm_provider = llm_provider or runtime.llm_provider
    timer.llm_model = llm_model or runtime.llm_model

    logger.info(
        "PIPELINE START workspace_id=%s conversation_id=%s history_length=%d",
        workspace_id,
        conversation_id,
        len(history),
    )
    logger.debug(
        "PIPELINE START query=%r history: %s",
        query,
        [{"role": m.role, "content": m.content} for m in history],
    )

    yield PipelineStage(stage="rewrite", label="Understanding your question…")
    with timer.step("rewrite"):
        rewrite_result = await _classify_and_rewrite(query, history, runtime)
    timer.intent = rewrite_result.intent.value
    top_chunks: list[dict[str, object]] = []

    if rewrite_result.intent == Intent.TRANSLATION:
        logger.info("TRANSLATION intent detected - skipping retrieval entirely")
    else:
        yield PipelineStage(stage="retrieve", label="Searching your documents…")
        with timer.step("search"):
            logger.debug("EMBEDDING request: text=%r", rewrite_result.query)
            query_vector = await (await get_embeddings()).embed_query(rewrite_result.query)
            logger.info("EMBEDDING result: dim=%d preview=%s", len(query_vector), query_vector[:5])

            strategy = get_strategy(rewrite_result.intent)
            ctx = RetrievalContext(
                workspace_id=workspace_id,
                conversation_id=conversation_id,
                query_vector=query_vector,
                rewritten_query=rewrite_result.query,
                entities=rewrite_result.entities,
                runtime=runtime,
            )
            logger.info("RETRIEVAL STRATEGY: intent=%s", rewrite_result.intent.value)
            candidates = await strategy.retrieve(ctx)

        yield PipelineStage(stage="rerank", label="Ranking the best matches…")
        with timer.step("rerank"):
            reranked = await timed_rerank(await get_reranker(), runtime, rewrite_result.query, candidates)
            top_chunks = await strategy.postprocess(reranked, ctx)
        logger.info(
            "TOP-K SELECTION: intent=%s keeping %d chunk(s): %s",
            rewrite_result.intent.value,
            len(top_chunks),
            [chunk.get("id") for chunk in top_chunks],
        )

    web_results: list[WebResult] = []
    web_search = get_web_search()
    if (
        web_search is not None
        and rewrite_result.intent != Intent.TRANSLATION
        and should_search_web(top_chunks, get_settings().web_search_min_score)
    ):
        yield PipelineStage(stage="web", label="Searching the web…")
        try:
            with timer.step("web"):
                web_results = await web_search.search(
                    rewrite_result.query, get_settings().web_search_max_results
                )
        except WebSearchError as exc:
            logger.warning("WEB SEARCH failed (%s) - answering from the documents only", exc)
        logger.info("WEB SEARCH: %d result(s) added", len(web_results))
        logger.debug("WEB SEARCH query: %r", rewrite_result.query)

    # Compression judges relevance against the user's actual question, not the
    # retrieval-only rewritten one. Only worth a stage of its own when it's
    # actually enabled - disabled, _compress_context() just joins the raw
    # chunks with no LLM call, fast enough that a progress stage for it would
    # be noise, not signal.
    if runtime.enable_context_compression and top_chunks:
        yield PipelineStage(stage="compress", label="Preparing context…")
    context_started = time.perf_counter()
    context_chunks = await _expand_to_sections(top_chunks)
    # With citations on, every passage gets a number the answer can cite.
    numbered = runtime.enable_citations
    if numbered:
        context_chunks, cited_chunks = _number_blocks(context_chunks)
    else:
        cited_chunks = top_chunks
    citations = _build_citations(cited_chunks)
    first_web_ref = len(context_chunks) + 1 if numbered else None
    citations += [
        Citation(
            document=result.title,
            page=None,
            section=None,
            score=0.0,
            url=result.url,
            ref=None if first_web_ref is None else first_web_ref + index,
        )
        for index, result in enumerate(web_results)
    ]
    context = await _compress_context(query, context_chunks, runtime)
    if rewrite_result.intent != Intent.TRANSLATION:
        timer.steps["context"] = int((time.perf_counter() - context_started) * 1000)
    if web_results:
        context = (context + "\n\n" if context else "") + format_web_context(web_results, first_web_ref)

    yield PipelineStage(stage="generate", label="Generating your answer…")

    system_content = (
        _TRANSLATION_SYSTEM_PROMPT
        if rewrite_result.intent == Intent.TRANSLATION
        else (runtime.system_prompt or _SYSTEM_PROMPT_TEMPLATE).format(
            context=context or "No relevant documents found."
        )
    )
    # Added after the prompt, so an admin's own system prompt gets it too.
    if numbered and context and rewrite_result.intent != Intent.TRANSLATION:
        system_content = f"{system_content}\n\n{citation_markers.INSTRUCTION}"
    messages: list[dict[str, str]] = [{"role": "system", "content": system_content}]
    messages.extend(_history_messages(history))
    messages.append({"role": "user", "content": query})

    logger.info(
        "FINAL GENERATION request: message_count=%d intent=%s",
        len(messages),
        rewrite_result.intent.value,
    )
    logger.debug("FINAL GENERATION messages sent to LLM: %r", messages)

    resolved_provider = llm_provider or runtime.llm_provider
    resolved_model = llm_model or runtime.llm_model

    base_url, api_key = connection or (None, None)
    answer_llm = get_llm_provider(llm_provider, llm_model, base_url=base_url, api_key=api_key)

    answer = ""
    with timer.step("generate"):
        async for piece in answer_llm.stream_generate(
            messages,
            temperature=runtime.llm_temperature,
            top_p=runtime.llm_top_p,
            max_tokens=runtime.llm_max_tokens,
        ):
            answer += piece
            yield piece

    logger.info(
        "FINAL GENERATION result: %d chars (provider=%s model=%s)",
        len(answer),
        resolved_provider,
        resolved_model,
    )
    logger.debug("FINAL GENERATION answer: %r", answer)

    used = citation_markers.cited_numbers(answer) & {citation.ref for citation in citations}
    if used:
        citations = [dataclasses.replace(citation, cited=citation.ref in used) for citation in citations]
    logger.info("CITATIONS used by the answer: %s", sorted(used) if used else "none marked")
    logger.info("PIPELINE END conversation_id=%s", conversation_id)

    yield ChatResult(citations=citations, llm_provider=resolved_provider, llm_model=resolved_model)


async def generate_conversation_title(query: str, answer: str) -> str:
    """Called once, after a conversation's first exchange, to replace the
    default placeholder title."""
    answer = citation_markers.strip_markers(answer)
    messages = [
        {"role": "system", "content": _TITLE_SYSTEM_PROMPT},
        {"role": "user", "content": f"User: {query}\nAssistant: {answer}"},
    ]
    logger.info("TITLE GENERATION request: answer_length=%d", len(answer))
    logger.debug("TITLE GENERATION query: %r", query)
    title = await _collect(get_llm_provider(), messages, get_runtime_settings())
    logger.debug("TITLE GENERATION raw LLM output: %r", title)
    result = _first_sentence(title)
    logger.debug("TITLE GENERATION result: %r", result)
    return result
