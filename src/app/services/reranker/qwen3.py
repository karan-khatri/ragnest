from __future__ import annotations

import asyncio
import time

from app.core.logging import get_rag_pipeline_logger
from app.services.reranker.base import RerankerProvider

logger = get_rag_pipeline_logger()

# Qwen3-Reranker is a causal LM that answers "yes"/"no" to "does this
# document answer the query?". The relevance score is P("yes"), a 0-1
# probability, so it is comparable with the other rerankers' min_score.
# Prompt format is the one published on the model card.
_PREFIX = (
    "<|im_start|>system\nJudge whether the Document meets the requirements based on the "
    'Query and the Instruct provided. Note that the answer can only be "yes" or "no".'
    "<|im_end|>\n<|im_start|>user\n"
)
_SUFFIX = "<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n"
_INSTRUCTION = (
    "Given a question about a technical book, retrieve passages that answer the question"
)
_MAX_LENGTH = 2048
_BATCH_SIZE = 4


class Qwen3Reranker(RerankerProvider):
    def __init__(self, model: str) -> None:
        # Imported here so the backend still starts (and the other rerankers
        # still work) if someone strips torch out of a slim image.
        import torch
        from transformers import AutoModelForCausalLM, AutoTokenizer

        self._torch = torch
        self._model_name = model
        logger.info("RERANKER loading Qwen3 model %r", model)
        self._tokenizer = AutoTokenizer.from_pretrained(model, padding_side="left")
        use_cuda = torch.cuda.is_available()
        self._device = "cuda" if use_cuda else "cpu"
        # fp16 on a GPU that supports it, fp32 on CPU (bf16/fp16 are slow there).
        dtype = torch.float16 if use_cuda else torch.float32
        self._model = AutoModelForCausalLM.from_pretrained(model, torch_dtype=dtype).to(self._device)
        self._model.eval()
        self._yes_id = self._tokenizer.convert_tokens_to_ids("yes")
        self._no_id = self._tokenizer.convert_tokens_to_ids("no")
        self._prefix_ids = self._tokenizer.encode(_PREFIX, add_special_tokens=False)
        self._suffix_ids = self._tokenizer.encode(_SUFFIX, add_special_tokens=False)
        logger.info("RERANKER Qwen3 model %r loaded on %s", model, self._device)

    def _score_batch(self, query: str, documents: list[str]) -> list[float]:
        torch = self._torch
        body_max = _MAX_LENGTH - len(self._prefix_ids) - len(self._suffix_ids)
        texts = [
            f"<Instruct>: {_INSTRUCTION}\n<Query>: {query}\n<Document>: {document}"
            for document in documents
        ]
        encoded = self._tokenizer(
            texts, padding=False, truncation=True, max_length=body_max, add_special_tokens=False
        )
        input_ids = [self._prefix_ids + ids + self._suffix_ids for ids in encoded["input_ids"]]
        batch = self._tokenizer.pad(
            {"input_ids": input_ids}, padding=True, return_tensors="pt"
        ).to(self._device)
        with torch.no_grad():
            logits = self._model(**batch).logits[:, -1, :]
        pair = torch.stack([logits[:, self._no_id], logits[:, self._yes_id]], dim=1)
        probabilities = torch.nn.functional.log_softmax(pair.float(), dim=1)[:, 1].exp()
        return probabilities.tolist()

    async def rerank(
        self, query: str, candidates: list[dict[str, object]]
    ) -> list[dict[str, object]]:
        logger.info(
            "RERANK request: query=%r candidate_count=%d model=%s",
            query,
            len(candidates),
            self._model_name,
        )
        if not candidates:
            return []

        def _rerank() -> list[dict[str, object]]:
            texts = [str(candidate.get("text", "")) for candidate in candidates]
            start = time.perf_counter()
            scores: list[float] = []
            for index in range(0, len(texts), _BATCH_SIZE):
                scores.extend(self._score_batch(query, texts[index : index + _BATCH_SIZE]))
            logger.info(
                "RERANK scored %d pairs in %.1fms",
                len(texts),
                (time.perf_counter() - start) * 1000,
            )
            for candidate, score in zip(candidates, scores, strict=True):
                candidate["score"] = float(score)
            return sorted(candidates, key=lambda candidate: candidate["score"], reverse=True)

        return await asyncio.to_thread(_rerank)
