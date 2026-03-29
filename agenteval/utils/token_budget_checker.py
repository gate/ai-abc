"""
Token Budget Checker Module

Pre-flight token budget check before sending a prompt, used to block prompts
that are obviously too large.

Encoding strategy:
- OpenAI models: use `o200k_base` (the official encoding for GPT-4o and later)
  for accurate local counting
- Anthropic models: no public local tokenizer is available, so use
  `o200k_base` as an approximation plus a correction factor
  For exact counts, call Anthropic's `count_tokens` API instead
"""

import threading
from dataclasses import dataclass
from typing import Optional

from ..config.config_loader import MODEL_REGISTRY, ModelInfo, Provider

try:
    import tiktoken

    _HAS_TIKTOKEN = True
except ImportError:
    tiktoken = None
    _HAS_TIKTOKEN = False

# Lazy initialization to avoid blocking imports while downloading encoder files
_ENCODING_LOCK = threading.Lock()
_ENCODING_O200K = None
_ENCODING_INIT_ATTEMPTED = False


def _get_encoding():
    """
    Lazily fetch the `o200k_base` encoder.

    The first `tiktoken.get_encoding()` call may download encoder data and block
    in restricted network environments, so this uses lazy init plus a timeout.
    Thread-safe via _ENCODING_LOCK to guard against concurrent initialization.
    """
    global _ENCODING_O200K, _ENCODING_INIT_ATTEMPTED

    if _ENCODING_O200K is not None:
        return _ENCODING_O200K

    with _ENCODING_LOCK:
        # Double-check after acquiring the lock
        if _ENCODING_O200K is not None:
            return _ENCODING_O200K

        if _ENCODING_INIT_ATTEMPTED:
            return None

        _ENCODING_INIT_ATTEMPTED = True

        if not _HAS_TIKTOKEN:
            return None

        import concurrent.futures

        try:
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
                future = executor.submit(tiktoken.get_encoding, "o200k_base")
                _ENCODING_O200K = future.result(timeout=5)  # 5-second timeout
        except (concurrent.futures.TimeoutError, Exception) as e:
            import logging
            logging.getLogger(__name__).warning(
                f"Failed to initialize tiktoken encoding (possibly due to a network issue): {e}. "
                "Token budget checking will be skipped."
            )
            _ENCODING_O200K = None

    return _ENCODING_O200K


# ============================================================
# Token counting
# ============================================================


def count_tokens(text: str) -> int:
    """
    Count text tokens with `o200k_base` before model-specific correction.

    For OpenAI GPT-4o+ models this is effectively exact.
    For Anthropic Claude models this is an approximation and should be
    multiplied by the correction factor.

    Raises:
        ImportError: Missing `tiktoken`
    """
    if not text:
        return 0
    encoding = _get_encoding()
    if encoding is None:
        # Fall back to a rough estimate when tiktoken is unavailable.
        # Approximation: 1 token ~= 4 English chars or ~= 2 CJK chars.
        # Use a conservative estimate here.
        return len(text) // 3
    return len(encoding.encode(text))


# ============================================================
# Budget checking
# ============================================================


@dataclass
class BudgetCheckResult:
    """Budget check result."""

    passed: bool
    estimated_tokens: int  # Estimated token count after correction
    budget: int  # Available budget: max_context - reserved
    overflow: int  # Overflow amount; <= 0 means within budget
    model: str
    max_context_tokens: int  # Model context window limit
    error_message: Optional[str] = None

    def __str__(self) -> str:
        if self.passed:
            return (
                f"[PASS] {self.model}: "
                f"~{self.estimated_tokens:,} tokens / {self.budget:,} budget"
            )
        return (
            f"[BLOCKED] {self.model}: "
            f"~{self.estimated_tokens:,} tokens exceeds {self.budget:,} budget "
            f"(overflow: {self.overflow:,}) — {self.error_message}"
        )


def check_budget(
    system_message: str,
    user_message: str,
    model: str,
    reserved_for_output: int = 4000,
) -> BudgetCheckResult:
    """
    Check whether a prompt fits within the model's token budget.

    Calculation:
    1. Count raw tokens locally with `o200k_base`
    2. Multiply by the model's `token_estimate_factor`
       (Claude uses a correction factor, OpenAI stays at 1.0)
    3. Compare against `(max_context - reserved_for_output)`

    Args:
        system_message: system prompt
        user_message: user prompt
        model: Model name, which must be registered in MODEL_REGISTRY
        reserved_for_output: Token budget reserved for model output, default 4000

    Returns:
        BudgetCheckResult
    """
    if model not in MODEL_REGISTRY:
        return BudgetCheckResult(
            passed=False,
            estimated_tokens=0,
            budget=0,
            overflow=0,
            model=model,
            max_context_tokens=0,
            error_message=(
                f"Unregistered model: '{model}'. Available models: {list(MODEL_REGISTRY.keys())}"
            ),
        )

    config = MODEL_REGISTRY[model]

    # 1) Local counting with o200k_base
    raw_tokens = count_tokens(system_message) + count_tokens(user_message)

    # 2) Overhead for message formatting such as role markers and separators
    raw_tokens += 8

    # 3) Model-specific correction factor (OpenAI = 1.0, Anthropic > 1.0)
    estimated_tokens = int(raw_tokens * config.token_estimate_factor)

    # 4) Determine whether the prompt fits the budget
    budget = config.max_context_tokens - reserved_for_output
    overflow = estimated_tokens - budget

    if overflow > 0:
        return BudgetCheckResult(
            passed=False,
            estimated_tokens=estimated_tokens,
            budget=budget,
            overflow=overflow,
            model=model,
            max_context_tokens=config.max_context_tokens,
            error_message=(
                f"Estimated prompt size is ~{estimated_tokens:,} tokens, "
                f"which exceeds the budget by {overflow:,} tokens "
                f"(limit {config.max_context_tokens:,} "
                f"- reserve {reserved_for_output:,} = {budget:,})"
            ),
        )

    return BudgetCheckResult(
        passed=True,
        estimated_tokens=estimated_tokens,
        budget=budget,
        overflow=overflow,
        model=model,
        max_context_tokens=config.max_context_tokens,
    )
