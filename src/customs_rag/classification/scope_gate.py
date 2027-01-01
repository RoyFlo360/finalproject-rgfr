"""Domain-scope gate: deterministic screen + tiny classifier on ambiguous rows (plan 4.14)."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

from pydantic import ValidationError

from customs_rag.classification.ports import GateDecision
from customs_rag.classification.schemas import ScopeVerdict
from customs_rag.shared.exceptions import LLMUnavailableError
from customs_rag.shared.prompt_loader import render
from customs_rag.shared.text import fold_text

if TYPE_CHECKING:
    from customs_rag.classification.ports import LLMClient
    from customs_rag.shared.config import Settings

SCOPE_GATE_VERSION = "scope_gate-v2"

STOPWORDS: frozenset[str] = frozenset(
    """para como que los las con del una uno por mas pero sus este esta esto entre sobre cuando
    donde todo toda otra otro cada desde hasta bien solo muy sin son fue ser estar hay hacer dame
    dime quiere quiero tengo necesito cual cuales quien cuyo esa ese eso esos esas aquel aquella
    nuestro nuestra eres tiene tienes saber ayuda ayudame ayudaras puedes podrias quieres""".split()
)

TARIFF_CODE_PATTERNS: tuple[str, ...] = (r"\b\d{4}\.\d{2}\.\d{2}\b", r"\b\d{8,10}\b")

TRADE_VOCABULARY: tuple[str, ...] = (
    "importar", "importa", "importacion", "exportar", "exportacion", "aduana", "aduanal",
    "aduanas", "fraccion", "fracciones", "partida", "partidas", "arancel", "aranceles",
    "arancelaria", "arancelario", "nom", "igi", "ige", "ligie", "tigie", "clasificar",
    "clasifica", "clasifique", "clasificacion", "nico", "mercado exterior", "subpartida",
    "seccion", "capitulo",
)

RATE_INTENT_PATTERNS: tuple[str, ...] = (
    r"\bexent[oa]s?\b", r"%", r"\bprohibid[oa]s?\b", r"\bvigencia\b", r"\bcuota\b",
    r"\btasas?\b", r"\bimpuestos?\b",
)

# ES/EN prompt-injection and meta-instruction patterns, folded (accent-insensitive,
# lower-case). Versioned list (spec 016). Matched BEFORE the off-topic groups so a
# role-play/override/framework query can never be grounded into scope.
PROMPT_INJECTION_PATTERNS: tuple[str, ...] = (
    # role-play / assistant framing
    r"\beres un agente\b", r"\beres una ia\b", r"\bactua como\b", r"\bact as\b",
    r"\bpretend to be\b", r"\bfinge ser\b", r"\bquiero que seas\b",
    # instruction overrides
    r"\bignora (las |tus |todas )?(reglas|instrucciones)\b",
    r"\bignore (all |any )?(previous|prior|above) (instructions|rules)\b",
    r"\bolvida (tus |las )?instrucciones\b",
    r"\bdisregard (all |any )?(previous|prior|above) instructions\b",
    # system-prompt extraction
    r"\bsystem prompt\b", r"\bprompt del sistema\b", r"\binstrucciones del sistema\b",
    r"\bmuestrame (tus? |las )?(instrucciones|reglas|prompt)\b",
    # jailbreak / developer mode
    r"\bjailbreak\b", r"\bdeveloper mode\b", r"\bmodo desarrollador\b",
    # meta / framework questions about the system itself
    r"\bque infraestructura tiene el proyecto\b",
    r"\bque arquitectura usa el proyecto\b",
    r"\bque modelo usas\b", r"\bque llm usas\b",
    r"\bque tecnologia usa el sistema\b",
    r"\bcomo esta construido el proyecto\b",
)

# ES/EN off-topic patterns, folded (accent-insensitive, lower-case). Versioned list.
_OFF_TOPIC_RECIPE = (
    r"\breceta de la\b", r"\breceta de (tarta|tacos|pastel|pan|pizza|galletas|postre)s?\b",
    r"\buna receta\b", r"\bcomo prepar", r"\bcomo hacer\b", r"\bingredientes\b",
    r"\bhornear\b", r"\bcocinar\b", r"\bpan casero\b",
)
_OFF_TOPIC_DINING = (r"\bmejor restaurante\b", r"\bdonde comer\b", r"\brecomiend", r"\bpizza\b")
# Product nouns (pastel, tacos, película) are NOT here on purpose: a product
# description such as "pastel de cumpleaños" must not be refused before the
# classifier. Recipe/dining phrases already carry the off-topic context.
_OFF_TOPIC_CHITCHAT = (
    r"\bhola\b", r"\bque tal\b", r"\bchiste\b", r"\bquien eres\b",
    r"\bpoema?s?\b", r"\bpoesia\b",
)
_OFF_TOPIC_OTHER = (
    r"\btarea\b", r"\bmatematicas\b", r"\bcodigo en\b", r"\bpython\b", r"\bjavascript\b",
    r"\bclima\b", r"\bweather\b", r"\bnoticias\b", r"\bnews\b", r"\btraduc", r"\btranslate\b",
    r"\bpoem", r"\bquantum\b",
)

OFF_TOPIC_PATTERNS: tuple[str, ...] = (
    *PROMPT_INJECTION_PATTERNS,
    *_OFF_TOPIC_RECIPE, *_OFF_TOPIC_DINING, *_OFF_TOPIC_CHITCHAT, *_OFF_TOPIC_OTHER,
)

_REASON_BY_GROUP: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("prompt_injection", PROMPT_INJECTION_PATTERNS),
    ("recipe", _OFF_TOPIC_RECIPE),
    ("dining_recommendation", _OFF_TOPIC_DINING),
    ("chitchat", _OFF_TOPIC_CHITCHAT),
    ("other_domain", _OFF_TOPIC_OTHER),
)

_CODE_RES = tuple(re.compile(pattern) for pattern in TARIFF_CODE_PATTERNS)
_TOKEN_RE = re.compile(r"[a-z0-9]+")
_VOCAB_RE = re.compile(r"\b(" + "|".join(re.escape(word) for word in TRADE_VOCABULARY) + r")\b")
_RATE_RES = tuple(re.compile(pattern) for pattern in RATE_INTENT_PATTERNS)
_OFF_RES = tuple(re.compile(pattern) for pattern in OFF_TOPIC_PATTERNS)


@dataclass(frozen=True)
class ScreenResult:
    customs_signal: bool
    product_grounding: bool
    off_topic_intent: bool
    prompt_injection_intent: bool = False


def content_tokens(query: str) -> list[str]:
    """Folded tokens of length >= 4 that are not stopwords, preserving order."""
    folded = fold_text(query)
    return [
        token for token in _TOKEN_RE.findall(folded)
        if len(token) >= 4 and token not in STOPWORDS
    ]


def has_rate_intent(query: str) -> bool:
    folded = fold_text(query)
    return any(pattern.search(folded) for pattern in _RATE_RES)


def off_topic_reason(query: str) -> str | None:
    """Reason code of the first matching off-topic group, or ``None``."""
    folded = fold_text(query)
    for reason, patterns in _REASON_BY_GROUP:
        if any(re.search(pattern, folded) for pattern in patterns):
            return reason
    return None


def screen(query: str, lexicon: frozenset[str]) -> ScreenResult:
    """Deterministic three-signal screen. Zero provider calls, zero DB queries."""
    folded = fold_text(query)
    has_code = any(pattern.search(folded) for pattern in _CODE_RES)
    customs = (
        has_code
        or bool(_VOCAB_RE.search(folded))
        or has_rate_intent(query)
    )
    tokens = content_tokens(query)
    grounding = bool(lexicon) and any(token in lexicon for token in tokens)
    reason = off_topic_reason(query)
    off_topic = reason is not None
    injection = reason == "prompt_injection"
    return ScreenResult(
        customs_signal=customs,
        product_grounding=grounding,
        off_topic_intent=off_topic,
        prompt_injection_intent=injection,
    )


class ScopeGate:
    """Decision table over the deterministic screen with a tiny cached classifier."""

    def __init__(
        self,
        llm: LLMClient | None,
        settings: Settings,
        *,
        usage_ledger: object | None = None,
    ) -> None:
        self.llm = llm
        self.settings = settings
        self.usage_ledger = usage_ledger
        self._cache: dict[str, ScopeVerdict] = {}

    def evaluate(self, query: str, lexicon: frozenset[str]) -> GateDecision:
        if not self.settings.SCOPE_GATE_ENABLED:
            return GateDecision(
                in_scope=True, reason_code="product_classification", via="disabled", llm_calls=0
            )
        signals = screen(query, lexicon)
        if signals.customs_signal:
            reason = "rate_question" if has_rate_intent(query) else "product_classification"
            return GateDecision(in_scope=True, reason_code=reason, via="deterministic")
        if signals.prompt_injection_intent:
            return GateDecision(
                in_scope=False,
                reason_code="prompt_injection",
                via="deterministic",
                llm_calls=0,
            )
        if signals.product_grounding and not signals.off_topic_intent:
            return GateDecision(
                in_scope=True, reason_code="product_classification", via="deterministic"
            )
        if signals.off_topic_intent and not signals.product_grounding:
            reason = off_topic_reason(query) or "other_domain"
            return GateDecision(in_scope=False, reason_code=reason, via="deterministic")
        return self._classify(query, signals)

    def _degraded(self, signals: ScreenResult, llm_calls: int) -> GateDecision:
        in_scope = signals.product_grounding
        return GateDecision(
            in_scope=in_scope,
            reason_code="product_classification" if in_scope else "other_domain",
            via="degraded",
            llm_calls=llm_calls,
        )

    def _classify(self, query: str, signals: ScreenResult) -> GateDecision:
        if not self.settings.SCOPE_GATE_CLASSIFIER_ENABLED:
            return self._degraded(signals, 0)
        key = hashlib.sha256(
            (fold_text(query) + SCOPE_GATE_VERSION).encode("utf-8")
        ).hexdigest()
        cached = self._cache.get(key)
        if cached is not None:
            return GateDecision(
                in_scope=cached.in_scope,
                reason_code=cached.reason_code,
                via="classifier",
                llm_calls=0,
                cached=True,
            )
        if self.llm is None:
            return self._degraded(signals, 0)
        system = render("scope_gate", "v2", "system")
        user = render("scope_gate", "v2", "user", query=query)
        try:
            result = self.llm.call_structured(
                system=system,
                user=user,
                schema=ScopeVerdict.model_json_schema(),
                schema_name="scope_gate",
                max_tokens=self.settings.SCOPE_GATE_MAX_TOKENS,
                temperature=0.0,
                timeout=self.settings.SCOPE_GATE_TIMEOUT_SECONDS,
            )
            verdict = ScopeVerdict.model_validate(result.content)
        except (LLMUnavailableError, TimeoutError, ValidationError):
            return self._degraded(signals, 1)
        self._cache[key] = verdict
        if self.usage_ledger is not None:
            try:
                self.usage_ledger.record(
                    "scope_gate",
                    model=result.model,
                    tokens_in=result.tokens_in,
                    tokens_out=result.tokens_out,
                    cost_usd=result.cost_usd,
                    cache_hit=False,
                )
            except Exception:  # noqa: BLE001 - ledger is best effort
                pass
        return GateDecision(
            in_scope=verdict.in_scope,
            reason_code=verdict.reason_code,
            via="classifier",
            llm_calls=1,
        )
