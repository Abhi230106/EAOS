"""Text Summarizer (rebuilt, D-09 option a): labelled LLM summary of a document, with quotes checked."""
from __future__ import annotations

import re

from pydantic import BaseModel, Field

from app.agents.base import BaseAgent
from app.agents.common import ARTIFACT, STR, LLMHealthMixin, call_tool, pick_source, schema
from app.contracts.agent import AgentResult, ExecutionMetrics
from app.contracts.enums import FindingsKind, RuntimeType
from app.core.errors import EAOSError, ErrorCode

CHUNK_CHARS = 6000
MAX_CHUNKS = 12


class ChunkSummary(BaseModel):
    summary: str = Field(description="3-6 sentence summary of this text")
    key_points: list[str] = Field(min_length=1, max_length=8)
    quotes: list[str] = Field(default_factory=list, max_length=4,
                              description="short sentences copied VERBATIM from the text that support the key points")


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip().lower()


def _chunks(text: str) -> list[str]:
    paras, out, cur = re.split(r"\n\s*\n", text), [], ""
    for p in paras:
        while len(p) > CHUNK_CHARS:  # very long paragraph: hard split
            out.append(p[:CHUNK_CHARS])
            p = p[CHUNK_CHARS:]
        if len(cur) + len(p) > CHUNK_CHARS and cur:
            out.append(cur)
            cur = ""
        cur += p + "\n\n"
    if cur.strip():
        out.append(cur)
    return out


class TextSummarizerAgent(LLMHealthMixin, BaseAgent):
    def __init__(self):
        super().__init__(
            "agent-text-summarizer", "Text Summarizer",
            "Summarises a document (text, Markdown or PDF) with a model: summary, key points and supporting quotes. "
            "Model-generated; quotes are checked verbatim against the document and unverifiable ones are flagged.",
            ["document_summarization", "text_summarization", "key_point_extraction"],
            runtime_type=RuntimeType.LLM, timeout_s=600, permitted_tools=("file_tool",),
            input_schema=schema(source=ARTIFACT, focus=STR),
            output_schema=schema(["findings", "summary"], findings={"type": "object"}, summary=STR,
                                 document={"type": "object"}, key_points={"type": "array"}, quotes={"type": "array"},
                                 disclaimer=STR))

    async def run(self, ctx):
        name, raw = pick_source(ctx, "document.txt", ["*.md", "*.txt", "*.pdf", "*.rst"])
        doc = await call_tool(ctx, "file_tool", "extract_text", content=raw)
        text = doc["text"]
        parts = _chunks(text)
        if len(parts) > MAX_CHUNKS:
            raise EAOSError(ErrorCode.INVALID_INPUT, f"document too long: {len(parts)} chunks of {CHUNK_CHARS} chars "
                            f"(limit {MAX_CHUNKS})", retryable=False)
        focus = ctx.inputs.get("focus")
        system = ("Summarise the text for a busy engineer. Use only the text. Quotes must be copied exactly."
                  + (f" Focus on: {focus}." if focus else ""))
        tin = tout = 0
        model = None
        partials: list[ChunkSummary] = []
        for i, part in enumerate(parts, 1):
            res = await ctx.generate([{"role": "system", "content": system},
                                      {"role": "user", "content": f"Part {i} of {len(parts)}:\n\n{part}"}],
                                     schema=ChunkSummary, purpose="summarization", temperature=0.2)
            partials.append(res.parsed)
            model = res.model
            tin += res.tokens_in or 0
            tout += res.tokens_out or 0
        final = partials[0]
        if len(partials) > 1:  # reduce step: combine part summaries
            joined = "\n\n".join(f"Part {i}: {p.summary}\nPoints: " + "; ".join(p.key_points)
                                 for i, p in enumerate(partials, 1))
            res = await ctx.generate([{"role": "system", "content": "Combine these part summaries of one document into "
                                       "one summary with key points. Do not add facts. Leave quotes empty."},
                                      {"role": "user", "content": joined}],
                                     schema=ChunkSummary, purpose="summarization", temperature=0.2)
            tin += res.tokens_in or 0
            tout += res.tokens_out or 0
            final = res.parsed
        norm_text = _norm(text)
        quotes = [{"quote": q, "verified": _norm(q) in norm_text} for p in partials for q in p.quotes]
        words = len(text.split())
        findings = {"artifact": name, "format": doc["format"], "pages": doc["pages"], "words": words,
                    "chunks": len(parts), "model": model, "key_points": final.key_points,
                    "quotes_verified": sum(q["verified"] for q in quotes), "quotes_total": len(quotes)}
        return AgentResult.ok({
            "findings": findings, "summary": final.summary, "key_points": final.key_points, "quotes": quotes,
            "document": {"name": name, "format": doc["format"], "pages": doc["pages"], "words": words,
                         "characters": len(text)},
            "disclaimer": "Model-generated summary; quotes marked unverified were not found verbatim in the document.",
        }, findings_kind=FindingsKind.MODEL_GENERATED,
            metrics=ExecutionMetrics(tokens_in=tin or None, tokens_out=tout or None))

