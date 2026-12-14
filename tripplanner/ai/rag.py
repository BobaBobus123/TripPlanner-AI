from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
import math
from pathlib import Path
import re
from typing import Literal

from tripplanner.models import PlanResponse

GUIDES_DIR = Path(__file__).resolve().parents[2] / "data" / "travel_guides"
_FRONTMATTER_RE = re.compile(
    r"\A---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|\Z)", re.DOTALL
)
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_TOKEN_RE = re.compile(r"[^\W_]+", re.UNICODE)
_STOP_WORDS = {
    "а", "або", "але", "без", "був", "буде", "в", "від", "він", "вона", "вони",
    "де", "для", "до", "є", "з", "за", "зі", "і", "із", "й", "коли", "мені",
    "ми", "можна", "на", "не", "по", "під", "при", "про", "та", "так", "там",
    "то", "тут", "у", "це", "цей", "ця", "ці", "чи", "що", "як", "які", "який",
    "яка", "яке", "a", "an", "and", "are", "for", "from", "in", "is", "of",
    "on", "or", "the", "to", "with",
}


@dataclass(frozen=True)
class KnowledgeChunk:
    chunk_id: str
    source_type: Literal["itinerary", "guide"]
    title: str
    section: str
    city: str
    aliases: tuple[str, ...]
    updated: str
    text: str


@dataclass(frozen=True)
class RetrievedChunk:
    source_id: int
    chunk_id: str
    source_type: Literal["itinerary", "guide"]
    title: str
    section: str
    updated: str
    score: float
    text: str


def _parse_frontmatter(raw: str) -> tuple[dict[str, str], str]:
    match = _FRONTMATTER_RE.match(raw)
    if not match:
        return {}, raw.strip()
    meta: dict[str, str] = {}
    for line in match.group(1).splitlines():
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        meta[key.strip().lower()] = value.strip()
    return meta, raw[match.end():].strip()


def _split_long_section(text: str, chunk_size: int = 480, overlap: int = 60) -> list[str]:
    if len(text) <= chunk_size:
        return [text]
    parts: list[str] = []
    start = 0
    while start < len(text):
        end = min(start + chunk_size, len(text))
        if end < len(text):
            boundary = text.rfind(" ", start + chunk_size // 2, end)
            if boundary > start:
                end = boundary
        piece = text[start:end].strip()
        if piece:
            parts.append(piece)
        if end >= len(text):
            break
        start = max(start + 1, end - overlap)
    return parts


@lru_cache(maxsize=4)
def load_travel_guide_chunks(guides_dir: Path = GUIDES_DIR) -> tuple[KnowledgeChunk, ...]:
    if not guides_dir.is_dir():
        return ()
    chunks: list[KnowledgeChunk] = []
    for file_path in sorted(guides_dir.glob("*.md")):
        meta, body = _parse_frontmatter(file_path.read_text(encoding="utf-8"))
        title = meta.get("title") or file_path.stem
        city = meta.get("city") or "general"
        aliases = tuple(
            alias.strip().casefold()
            for alias in (meta.get("aliases") or city).split(",")
            if alias.strip()
        )
        updated = meta.get("updated") or "2026-12-09"
        sections: list[tuple[str, list[str]]] = []
        current_section = "Загальне"
        current_lines: list[str] = []
        for line in body.splitlines():
            heading = _HEADING_RE.match(line)
            if heading:
                if current_lines:
                    sections.append((current_section, current_lines))
                current_section = heading.group(2).strip()
                current_lines = [line]
            else:
                current_lines.append(line)
        if current_lines:
            sections.append((current_section, current_lines))

        idx = 0
        for section, lines in sections:
            section_text = "\n".join(lines).strip()
            if not section_text:
                continue
            for piece in _split_long_section(section_text):
                chunks.append(
                    KnowledgeChunk(
                        chunk_id=f"guide:{file_path.stem}:{idx}",
                        source_type="guide",
                        title=title,
                        section=section,
                        city=city,
                        aliases=aliases,
                        updated=updated,
                        text=piece,
                    )
                )
                idx += 1
    return tuple(chunks)


def build_itinerary_chunks(plan: PlanResponse) -> list[KnowledgeChunk]:
    city = plan.destination
    updated = plan.created_at.date().isoformat()
    chunks: list[KnowledgeChunk] = []

    overview_parts = [
        f"Напрямок: {plan.destination}.",
        f"Дати: {plan.start_date.isoformat()} — {plan.end_date.isoformat()} ({len(plan.days)} дн.).",
        f"Бюджет: {plan.budget} {plan.currency} на {plan.traveler_count} осіб.",
    ]
    if plan.origin:
        overview_parts.append(f"Місто виїзду: {plan.origin}.")
    if plan.travel_tips:
        overview_parts.append("Поради маршруту: " + " ".join(plan.travel_tips))
    if plan.missing_data:
        overview_parts.append(
            "Відсутні або непідтверджені дані: " + "; ".join(plan.missing_data) + "."
        )
    if plan.live_info and plan.live_info.walking_estimate:
        walk = plan.live_info.walking_estimate
        km = round(walk.distance_meters / 1000, 1)
        mins = max(1, round(walk.duration_seconds / 60))
        overview_parts.append(
            f"Піша прогулянка по {walk.stops} точках: ~{km} км, ~{mins} хв."
        )
    if plan.live_info and plan.live_info.holidays:
        holidays_str = ", ".join(
            f"{h.date} ({h.local_name})" for h in plan.live_info.holidays
        )
        overview_parts.append(f"Державні свята у дати поїздки: {holidays_str}.")

    chunks.append(
        KnowledgeChunk(
            chunk_id="itinerary:overview",
            source_type="itinerary",
            title=f"Маршрут — {plan.destination}",
            section="Огляд подорожі та бюджет",
            city=city,
            aliases=(city.casefold(),),
            updated=updated,
            text=" ".join(overview_parts),
        )
    )

    if plan.live_info and plan.live_info.weather:
        weather_lines = [
            f"{w.date}: {w.temperature_min}..{w.temperature_max}°C, ймовірність опадів {w.precipitation_probability or 0}%"
            for w in plan.live_info.weather
        ]
        chunks.append(
            KnowledgeChunk(
                chunk_id="itinerary:weather",
                source_type="itinerary",
                title=f"Маршрут — {plan.destination}",
                section="Прогноз погоди (Open-Meteo)",
                city=city,
                aliases=(city.casefold(),),
                updated=updated,
                text="Прогноз погоди за днями поїздки: " + "; ".join(weather_lines) + ".",
            )
        )

    for day_idx, day in enumerate(plan.days, start=1):
        lines = [f"День {day_idx} ({day.date.isoformat()}):"]
        for act in day.activities:
            if isinstance(act, str):
                lines.append(f"- {act}")
            else:
                lines.append(
                    f"- [{act.time_block}] {act.place_name}: {act.action} "
                    f"({act.why_it_fits}) Логістика: {act.logistics}"
                )
        chunks.append(
            KnowledgeChunk(
                chunk_id=f"itinerary:day-{day_idx}",
                source_type="itinerary",
                title=f"Маршрут — {plan.destination}",
                section=f"День {day_idx} ({day.date.isoformat()})",
                city=city,
                aliases=(city.casefold(),),
                updated=updated,
                text="\n".join(lines),
            )
        )
    return chunks


_ORDINAL_AND_DOMAIN_ALIASES = {
    "перший": "1",
    "першого": "1",
    "першому": "1",
    "другий": "2",
    "другого": "2",
    "другому": "2",
    "третій": "3",
    "третього": "3",
    "третьому": "3",
    "четвертий": "4",
    "четвертого": "4",
    "четвертому": "4",
    "вартість": "бюджет",
    "коштує": "бюджет",
    "гроші": "бюджет",
    "витрати": "бюджет",
    "дощ": "погода",
    "температура": "погода",
    "опади": "погода",
    "метро": "транспорт",
    "трамвай": "транспорт",
    "автобус": "транспорт",
    "проїзд": "транспорт",
}


def _word_tokens(text: str) -> list[str]:
    tokens = [
        tok
        for tok in _TOKEN_RE.findall(text.casefold())
        if tok not in _STOP_WORDS and (len(tok) >= 2 or tok.isdigit())
    ]
    return [_ORDINAL_AND_DOMAIN_ALIASES.get(tok, tok) for tok in tokens]


def _hybrid_features(text: str) -> Counter[str]:
    words = _word_tokens(text)
    counts: Counter[str] = Counter(words)
    for word in words:
        if len(word) >= 4:
            for i in range(len(word) - 3):
                counts[f"ng:{word[i:i + 4]}"] += 1
    return counts


def compute_retrieval_metrics(
    retrieved: list[RetrievedChunk],
    expected_keywords: list[str],
    *,
    k: int = 4,
) -> dict[str, float]:
    """Compute hit@k and term recall@k over top-k retrieved chunks."""
    window = retrieved[:k]
    if not expected_keywords:
        return {"hit_at_k": 1.0 if window else 0.0, "recall_at_k": 1.0 if window else 0.0}
    haystack = " ".join(f"{c.title} {c.section} {c.text}" for c in window).casefold()
    matched = sum(1 for kw in expected_keywords if kw.casefold() in haystack)
    return {
        "hit_at_k": 1.0 if matched > 0 else 0.0,
        "recall_at_k": round(matched / len(expected_keywords), 4),
    }


def _matches_destination(chunk: KnowledgeChunk, destination: str) -> bool:
    if chunk.source_type == "itinerary":
        return True
    if chunk.city.casefold() == "general":
        return True
    dest_norm = destination.casefold().strip()
    if not dest_norm:
        return False
    return any(
        alias in dest_norm or dest_norm in alias for alias in chunk.aliases
    )


def retrieve_chunks(
    question: str,
    plan: PlanResponse,
    *,
    top_k: int = 4,
    threshold: float = 0.12,
    guides_dir: Path = GUIDES_DIR,
) -> list[RetrievedChunk]:
    """Hybrid BM25 + TF-IDF n-gram cosine retrieval over itinerary and city guides."""
    query_words = _word_tokens(question)
    query_features = _hybrid_features(question)
    if not query_words or not query_features:
        return []

    candidates = build_itinerary_chunks(plan) + [
        chunk
        for chunk in load_travel_guide_chunks(guides_dir)
        if _matches_destination(chunk, plan.destination)
    ]
    if not candidates:
        return []

    doc_words = [_word_tokens(f"{c.title} {c.section} {c.text}") for c in candidates]
    doc_features = [_hybrid_features(f"{c.title} {c.section} {c.text}") for c in candidates]
    n_docs = len(candidates)
    avgdl = max(1.0, sum(len(w) for w in doc_words) / n_docs)

    word_df: Counter[str] = Counter()
    for words in doc_words:
        for token in set(words):
            word_df[token] += 1

    feat_df: Counter[str] = Counter()
    for feats in doc_features:
        for feat in feats:
            feat_df[feat] += 1

    k1 = 1.5
    b = 0.75
    bm25_scores: list[float] = []
    for words in doc_words:
        tf = Counter(words)
        dl = len(words) or 1
        score = 0.0
        for q_tok in query_words:
            freq = tf.get(q_tok, 0)
            if not freq:
                continue
            df = word_df.get(q_tok, 0)
            idf = math.log(1.0 + (n_docs - df + 0.5) / (df + 0.5))
            score += idf * (freq * (k1 + 1.0)) / (freq + k1 * (1.0 - b + b * dl / avgdl))
        bm25_scores.append(score)

    max_bm25 = max(bm25_scores) if bm25_scores else 0.0

    def _tfidf_vec(feats: Counter[str]) -> dict[str, float]:
        vec: dict[str, float] = {}
        for feat, cnt in feats.items():
            df = feat_df.get(feat, 0)
            idf = math.log((n_docs + 1.0) / (df + 1.0)) + 1.0
            vec[feat] = (1.0 + math.log(cnt)) * idf
        return vec

    q_vec = _tfidf_vec(query_features)
    q_norm = math.sqrt(sum(v * v for v in q_vec.values())) or 1.0

    scored: list[tuple[float, KnowledgeChunk]] = []
    for idx, chunk in enumerate(candidates):
        d_vec = _tfidf_vec(doc_features[idx])
        d_norm = math.sqrt(sum(v * v for v in d_vec.values())) or 1.0
        dot = sum(q_val * d_vec[f] for f, q_val in q_vec.items() if f in d_vec)
        cosine = dot / (q_norm * d_norm)
        bm25_norm = (bm25_scores[idx] / max_bm25) if max_bm25 > 0 else 0.0
        hybrid = 0.55 * bm25_norm + 0.45 * cosine
        # Require actual lexical/n-gram overlap so unrelated queries abstain cleanly
        if dot <= 0.0 or cosine < 0.05:
            continue
        if hybrid >= threshold:
            scored.append((hybrid, chunk))

    scored.sort(key=lambda item: (-item[0], item[1].chunk_id))
    seen_texts: set[str] = set()
    results: list[RetrievedChunk] = []
    for hybrid_score, chunk in scored:
        key = chunk.text.strip().casefold()
        if key in seen_texts:
            continue
        seen_texts.add(key)
        results.append(
            RetrievedChunk(
                source_id=len(results) + 1,
                chunk_id=chunk.chunk_id,
                source_type=chunk.source_type,
                title=chunk.title,
                section=chunk.section,
                updated=chunk.updated,
                score=round(hybrid_score, 4),
                text=chunk.text,
            )
        )
        if len(results) >= top_k:
            break
    return results
