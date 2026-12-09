"""Gemini AI Gateway - Google Gemini integration for image and text analysis."""

from __future__ import annotations

import hashlib
import logging
import os
import random
import threading
import time
import uuid
from collections import OrderedDict
from enum import Enum
from typing import Any, Optional

from google import genai
from google.genai import errors, types
from pydantic import BaseModel, ConfigDict, Field, field_validator

try:
    from black_assistant.logging_config import sanitize_text
except ImportError:
    def sanitize_text(text: str) -> str:
        """Fallback text sanitizer if logging_config is unavailable."""
        return text

logger = logging.getLogger("black_assistant.gemini")

DEFAULT_IMAGE_PROMPT: str = (
    "Analyze this screenshot. Describe what you see, identify key information, "
    "and provide any relevant insights. Structure your response clearly."
)

DEFAULT_TEXT_PROMPT: str = (
    "Analyze the following text. Provide a clear summary, identify key points, "
    "and offer relevant insights."
)

REFERENCE_CONTEXT_HEADER: str = "Reference Context"


class GeminiGatewayError(Exception):
    """Base exception class for Gemini AI Gateway operations."""


class GeminiAPIError(GeminiGatewayError):
    """Exception raised when Google Gemini API encounters an error or retries fail."""

    def __init__(
        self,
        message: str,
        status_code: Optional[int] = None,
        details: Optional[dict[str, Any]] = None,
        original_exception: Optional[Exception] = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.details = details or {}
        self.original_exception = original_exception


class AnalysisType(str, Enum):
    """Enumeration of supported Gemini analysis operation types."""

    IMAGE = "IMAGE"
    TEXT = "TEXT"
    IMAGE_WITH_CONTEXT = "IMAGE_WITH_CONTEXT"
    TEXT_WITH_CONTEXT = "TEXT_WITH_CONTEXT"


class GeminiConfig(BaseModel):
    """Configuration settings for the Google Gemini AI Gateway.

    Attributes:
        api_key: Google Gemini API key. Defaults to GEMINI_API_KEY environment variable.
        model_name: Model identifier string (default: 'gemini-2.0-flash').
        max_retries: Maximum number of retry attempts for transient errors (default: 3).
        base_timeout: Base timeout in seconds for API calls (default: 30.0).
        max_timeout: Maximum timeout ceiling in seconds (default: 120.0).
        temperature: Generation temperature between 0.0 and 2.0 (default: 0.3).
        max_output_tokens: Maximum token count allowed in response (default: 4096).
        enable_caching: Flag to enable LRU caching for text queries (default: True).
    """

    model_config = ConfigDict(arbitrary_types_allowed=True, extra="ignore")

    api_key: str = Field(
        default_factory=lambda: os.getenv("GEMINI_API_KEY", ""),
        description="Google Gemini API key (defaults to GEMINI_API_KEY env var).",
    )
    model_name: str = Field(
        default="gemini-2.0-flash",
        description="Google Gemini model identifier.",
    )
    max_retries: int = Field(
        default=3,
        ge=0,
        description="Maximum retry attempts on transient network or API errors.",
    )
    base_timeout: float = Field(
        default=30.0,
        gt=0.0,
        description="Base timeout in seconds for API calls.",
    )
    max_timeout: float = Field(
        default=120.0,
        gt=0.0,
        description="Maximum timeout ceiling in seconds.",
    )
    temperature: float = Field(
        default=0.3,
        ge=0.0,
        le=2.0,
        description="Sampling temperature for model generation.",
    )
    max_output_tokens: int = Field(
        default=4096,
        gt=0,
        description="Maximum output tokens generated in response.",
    )
    enable_caching: bool = Field(
        default=True,
        description="Enable in-memory LRU caching for text analyses.",
    )

    @field_validator("api_key", mode="before")
    @classmethod
    def _validate_api_key(cls, value: Any) -> str:
        """Resolve API key from environment variable if empty or not provided."""
        if value is None or (isinstance(value, str) and not value.strip()):
            return os.getenv("GEMINI_API_KEY", "")
        return str(value).strip()

    def __repr__(self) -> str:
        """Mask API key in string representation to prevent accidental log leaks."""
        masked_key = (
            f"{self.api_key[:4]}...{self.api_key[-4:]}"
            if len(self.api_key) > 8
            else "***REDACTED***"
        )
        return (
            f"GeminiConfig(model_name={self.model_name!r}, "
            f"api_key={masked_key!r}, "
            f"max_retries={self.max_retries}, "
            f"base_timeout={self.base_timeout}, "
            f"max_timeout={self.max_timeout}, "
            f"temperature={self.temperature}, "
            f"max_output_tokens={self.max_output_tokens}, "
            f"enable_caching={self.enable_caching})"
        )


class AnalysisRequest(BaseModel):
    """Analysis request payload sent to the Gemini AI Gateway.

    Attributes:
        request_id: Unique correlation identifier for tracking (auto UUID).
        analysis_type: Classification of the analysis operation.
        image_data: Optional raw byte content of the input image.
        text_content: Optional text body to analyze.
        context_documents: Optional list of reference context text strings.
        custom_prompt: Optional custom prompt instruction overriding defaults.
        created_at: Unix epoch timestamp when request was created.
    """

    model_config = ConfigDict(arbitrary_types_allowed=True)

    request_id: str = Field(
        default_factory=lambda: str(uuid.uuid4()),
        description="Unique request correlation identifier.",
    )
    analysis_type: AnalysisType = Field(
        description="Classification of the analysis task.",
    )
    image_data: Optional[bytes] = Field(
        default=None,
        description="Raw image bytes (PNG format) for multimodal inspection.",
    )
    text_content: Optional[str] = Field(
        default=None,
        description="Input text body for summarization or analysis.",
    )
    context_documents: list[str] = Field(
        default_factory=list,
        description="List of auxiliary context documents prepended as reference material.",
    )
    custom_prompt: Optional[str] = Field(
        default=None,
        description="Custom prompt instructions overriding default prompts.",
    )
    created_at: float = Field(
        default_factory=time.time,
        description="Unix timestamp when request was constructed.",
    )


class AnalysisResponse(BaseModel):
    """Structured response returned by the Gemini AI Gateway.

    Attributes:
        request_id: Correlation ID matching the originating AnalysisRequest.
        content: Text generated by the Gemini model.
        model_used: Gemini model identifier used for inference.
        analysis_type: String representation of the AnalysisType executed.
        latency_ms: Total end-to-end processing latency in milliseconds.
        token_count: Total token consumption reported by API metadata.
        confidence_note: Qualitative assessment of response confidence and conditions.
        limitations: List of applicable caveats, safety notices, or constraints.
        raw_response: Sanitized dictionary representation of raw API response.
        cached: True if the result was served from the in-memory LRU cache.
        timestamp: Unix epoch timestamp when response was generated or retrieved.
    """

    model_config = ConfigDict(arbitrary_types_allowed=True)

    request_id: str = Field(
        description="Correlation identifier matching the originating AnalysisRequest.",
    )
    content: str = Field(
        description="Text generated by the Gemini model.",
    )
    model_used: str = Field(
        description="Gemini model identifier used for inference.",
    )
    analysis_type: str = Field(
        description="String value of the AnalysisType executed.",
    )
    latency_ms: float = Field(
        description="End-to-end execution latency in milliseconds.",
    )
    token_count: Optional[int] = Field(
        default=None,
        description="Total token consumption reported by API usage metadata.",
    )
    confidence_note: Optional[str] = Field(
        default=None,
        description="Qualitative assessment of response confidence and conditions.",
    )
    limitations: list[str] = Field(
        default_factory=list,
        description="Known limitations, safety notices, or constraints for this response.",
    )
    raw_response: Optional[dict[str, Any]] = Field(
        default=None,
        description="Sanitized metadata dictionary extracted from the raw API response.",
    )
    cached: bool = Field(
        default=False,
        description="Indicates whether this response was retrieved from LRU cache.",
    )
    timestamp: float = Field(
        default_factory=time.time,
        description="Unix epoch timestamp when response was created.",
    )


class LRUCache:
    """Thread-safe Least Recently Used (LRU) in-memory cache for analysis results."""

    def __init__(self, capacity: int = 128) -> None:
        """Initialize LRU cache with fixed maximum capacity.

        Args:
            capacity: Maximum number of entries before oldest are evicted.
        """
        self._capacity = max(1, capacity)
        self._cache: OrderedDict[str, AnalysisResponse] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key: str) -> Optional[AnalysisResponse]:
        """Retrieve an item from cache and move it to the end (most recently used).

        Args:
            key: Cache lookup key.

        Returns:
            Cached AnalysisResponse if found, otherwise None.
        """
        with self._lock:
            if key not in self._cache:
                return None
            self._cache.move_to_end(key)
            return self._cache[key]

    def put(self, key: str, value: AnalysisResponse) -> None:
        """Insert or update an item in cache, evicting oldest if capacity exceeded.

        Args:
            key: Cache key.
            value: AnalysisResponse value to store.
        """
        with self._lock:
            if key in self._cache:
                self._cache.move_to_end(key)
            self._cache[key] = value
            if len(self._cache) > self._capacity:
                self._cache.popitem(last=False)

    def clear(self) -> None:
        """Clear all cached entries."""
        with self._lock:
            self._cache.clear()

    def __len__(self) -> int:
        """Return the current number of cached entries."""
        with self._lock:
            return len(self._cache)


class GeminiGateway:
    """Gateway orchestrator for Google Gemini multimodal vision and text reasoning.

    Implements robust error handling, exponential backoff with jitter,
    in-memory LRU caching, detailed diagnostics telemetry, and safe credential isolation.
    """

    def __init__(
        self,
        config: GeminiConfig,
        client: Optional[genai.Client] = None,
    ) -> None:
        """Initialize the Gemini Gateway.

        Args:
            config: GeminiConfig instance containing API key and execution parameters.
            client: Optional pre-configured genai.Client instance (useful for unit testing).

        Raises:
            ValueError: If no valid API key is present in config or environment.
        """
        self._config = config
        if not self._config.api_key or not self._config.api_key.strip():
            raise ValueError(
                "Gemini API key is required. Set the GEMINI_API_KEY environment variable "
                "or pass api_key in GeminiConfig."
            )

        if client is not None:
            self._client = client
        else:
            self._client = genai.Client(
                api_key=self._config.api_key,
                http_options=types.HttpOptions(timeout=self._config.base_timeout),
            )

        self._cache = LRUCache(capacity=256)
        self._is_shutdown = False

        # Operational telemetry and metrics
        self._stats_lock = threading.Lock()
        self._total_requests: int = 0
        self._successful_requests: int = 0
        self._failed_requests: int = 0
        self._retry_count: int = 0
        self._cached_requests: int = 0
        self._cache_hits: int = 0
        self._cache_misses: int = 0
        self._total_latency_ms: float = 0.0
        self._min_latency_ms: float = float("inf")
        self._max_latency_ms: float = 0.0
        self._total_tokens: int = 0
        self._error_counts: dict[str, int] = {}
        self._last_error: Optional[str] = None
        self._last_request_timestamp: Optional[float] = None

        logger.info(
            "GeminiGateway initialized (model=%s, max_retries=%d, timeout=%.1fs, caching=%s)",
            self._config.model_name,
            self._config.max_retries,
            self._config.base_timeout,
            self._config.enable_caching,
        )

    def analyze_image(
        self,
        image_data: bytes,
        prompt: Optional[str] = None,
        context: Optional[list[str]] = None,
    ) -> AnalysisResponse:
        """Analyze an image using the Gemini multimodal vision model.

        Args:
            image_data: Raw byte payload of the image (PNG format expected).
            prompt: Optional custom prompt instruction overriding the default.
            context: Optional list of reference context text strings.

        Returns:
            AnalysisResponse containing model output, latency, and metadata.

        Raises:
            ValueError: If image_data is empty.
            RuntimeError: If gateway has been shut down.
            GeminiAPIError: If API call fails after retries or encounters client error.
        """
        if not image_data:
            raise ValueError("image_data cannot be empty for image analysis")

        context_docs = context if context is not None else []
        analysis_type = (
            AnalysisType.IMAGE_WITH_CONTEXT
            if context_docs
            else AnalysisType.IMAGE
        )

        logger.info(
            "analyze_image invoked: size_bytes=%d, has_prompt=%s, context_docs_count=%d",
            len(image_data),
            prompt is not None,
            len(context_docs),
        )

        request = AnalysisRequest(
            analysis_type=analysis_type,
            image_data=image_data,
            custom_prompt=prompt,
            context_documents=context_docs,
        )
        return self._execute_with_retry(request)

    def analyze_text(
        self,
        text: str,
        prompt: Optional[str] = None,
        context: Optional[list[str]] = None,
    ) -> AnalysisResponse:
        """Analyze text using the Gemini reasoning model.

        Args:
            text: Input text content to analyze or summarize.
            prompt: Optional custom prompt instruction overriding the default.
            context: Optional list of reference context text strings.

        Returns:
            AnalysisResponse containing model output, latency, and metadata.

        Raises:
            ValueError: If text is empty or whitespace.
            RuntimeError: If gateway has been shut down.
            GeminiAPIError: If API call fails after retries or encounters client error.
        """
        if not text or not text.strip():
            raise ValueError("text cannot be empty for text analysis")

        context_docs = context if context is not None else []
        analysis_type = (
            AnalysisType.TEXT_WITH_CONTEXT
            if context_docs
            else AnalysisType.TEXT
        )

        logger.info(
            "analyze_text invoked: text_len=%d, has_prompt=%s, context_docs_count=%d",
            len(text),
            prompt is not None,
            len(context_docs),
        )

        request = AnalysisRequest(
            analysis_type=analysis_type,
            text_content=text,
            custom_prompt=prompt,
            context_documents=context_docs,
        )
        return self._execute_with_retry(request)

    def _build_prompt(self, request: AnalysisRequest) -> str:
        """Build the complete prompt string including context documents if present.

        Args:
            request: The AnalysisRequest containing prompt and optional context.

        Returns:
            Formatted prompt string.
        """
        if request.analysis_type in (AnalysisType.IMAGE, AnalysisType.IMAGE_WITH_CONTEXT):
            base_prompt = request.custom_prompt or DEFAULT_IMAGE_PROMPT
        else:
            base_prompt = request.custom_prompt or DEFAULT_TEXT_PROMPT

        if request.context_documents:
            context_sections: list[str] = [f"{REFERENCE_CONTEXT_HEADER}:"]
            for idx, doc in enumerate(request.context_documents, 1):
                clean_doc = doc.strip()
                if len(request.context_documents) > 1:
                    context_sections.append(f"[Document {idx}]\n{clean_doc}")
                else:
                    context_sections.append(clean_doc)
            context_block = "\n\n".join(context_sections)
            return f"{context_block}\n\n{base_prompt}"

        return base_prompt

    def _build_contents(self, request: AnalysisRequest) -> list[Any]:
        """Build the contents list parameter for the Google GenAI API call.

        Args:
            request: AnalysisRequest containing inputs.

        Returns:
            List of content elements (types.Part, strings) for the model.

        Raises:
            ValueError: If mandatory payload for the requested analysis type is missing.
        """
        prompt = self._build_prompt(request)
        contents: list[Any] = []

        if request.analysis_type in (AnalysisType.IMAGE, AnalysisType.IMAGE_WITH_CONTEXT):
            if not request.image_data:
                raise ValueError("image_data is required for image analysis")
            image_part = types.Part.from_bytes(
                data=request.image_data,
                mime_type="image/png",
            )
            contents.append(image_part)
            contents.append(prompt)
        elif request.analysis_type in (AnalysisType.TEXT, AnalysisType.TEXT_WITH_CONTEXT):
            if not request.text_content:
                raise ValueError("text_content is required for text analysis")
            contents.append(prompt)
            contents.append(request.text_content)
        else:
            if request.image_data:
                contents.append(
                    types.Part.from_bytes(data=request.image_data, mime_type="image/png")
                )
            contents.append(prompt)
            if request.text_content:
                contents.append(request.text_content)

        return contents

    def _execute_with_retry(self, request: AnalysisRequest) -> AnalysisResponse:
        """Execute the analysis request with retry, backoff, and caching.

        Args:
            request: AnalysisRequest to process.

        Returns:
            AnalysisResponse containing generated output and metadata.

        Raises:
            RuntimeError: If gateway is shut down.
            GeminiAPIError: If all retry attempts fail or a non-retryable error occurs.
            errors.APIError: If Google GenAI client encounters a permanent API error.
        """
        if self._is_shutdown:
            raise RuntimeError("GeminiGateway has been shut down.")

        total_start = time.perf_counter()

        with self._stats_lock:
            self._total_requests += 1
            self._last_request_timestamp = time.time()

        # Check in-memory LRU cache for text analyses
        cache_key: Optional[str] = None
        if self._config.enable_caching and request.analysis_type in (
            AnalysisType.TEXT,
            AnalysisType.TEXT_WITH_CONTEXT,
        ):
            cache_key = self._compute_cache_key(request)
            if cache_key:
                cached_resp = self._cache.get(cache_key)
                if cached_resp is not None:
                    cached_latency = round((time.perf_counter() - total_start) * 1000.0, 2)
                    self._record_cache_hit(cached_latency)
                    logger.info(
                        "Cache hit for request id=%s (type=%s)",
                        request.request_id,
                        request.analysis_type.value,
                    )
                    cached_limitations = list(cached_resp.limitations)
                    if "Cached response" not in " ".join(cached_limitations):
                        cached_limitations.append("Cached response: served from in-memory LRU cache")
                    return cached_resp.model_copy(
                        update={
                            "request_id": request.request_id,
                            "cached": True,
                            "latency_ms": cached_latency,
                            "timestamp": time.time(),
                            "limitations": cached_limitations,
                        }
                    )
                with self._stats_lock:
                    self._cache_misses += 1

        contents = self._build_contents(request)
        max_attempts = max(1, self._config.max_retries + 1)
        last_exception: Optional[Exception] = None

        for attempt in range(1, max_attempts + 1):
            attempt_timeout = min(
                self._config.base_timeout * (1.5 ** (attempt - 1)),
                self._config.max_timeout,
            )

            gen_config = types.GenerateContentConfig(
                temperature=self._config.temperature,
                max_output_tokens=self._config.max_output_tokens,
                http_options=types.HttpOptions(timeout=attempt_timeout),
            )

            logger.info(
                "Gemini API request: id=%s type=%s model=%s attempt=%d/%d timeout=%.1fs",
                request.request_id,
                request.analysis_type.value,
                self._config.model_name,
                attempt,
                max_attempts,
                attempt_timeout,
            )

            try:
                response = self._client.models.generate_content(
                    model=self._config.model_name,
                    contents=contents,
                    config=gen_config,
                )

                latency_ms = round((time.perf_counter() - total_start) * 1000.0, 2)
                content_text = response.text or ""

                token_count: Optional[int] = None
                if response.usage_metadata and hasattr(response.usage_metadata, "total_token_count"):
                    token_count = response.usage_metadata.total_token_count

                confidence_note, limitations = self._assess_confidence_and_limitations(
                    request=request,
                    response=response,
                )

                raw_dict: Optional[dict[str, Any]] = None
                try:
                    raw_dict = response.model_dump(mode="json", exclude={"sdk_http_response"})
                except Exception:
                    pass

                analysis_response = AnalysisResponse(
                    request_id=request.request_id,
                    content=content_text,
                    model_used=self._config.model_name,
                    analysis_type=request.analysis_type.value,
                    latency_ms=latency_ms,
                    token_count=token_count,
                    confidence_note=confidence_note,
                    limitations=limitations,
                    raw_response=raw_dict,
                    cached=False,
                    timestamp=time.time(),
                )

                if cache_key and self._config.enable_caching:
                    self._cache.put(cache_key, analysis_response)

                self._record_success(latency_ms=latency_ms, token_count=token_count)

                logger.info(
                    "Gemini API success: id=%s latency=%.2fms tokens=%s",
                    request.request_id,
                    latency_ms,
                    token_count,
                )
                return analysis_response

            except Exception as exc:
                last_exception = exc
                is_retryable = self._is_retryable_error(exc)
                error_name = type(exc).__name__

                logger.warning(
                    "Gemini API call failed (attempt %d/%d, error_type=%s, retryable=%s): %s",
                    attempt,
                    max_attempts,
                    error_name,
                    is_retryable,
                    sanitize_text(str(exc)),
                )

                if attempt < max_attempts and is_retryable:
                    self._record_retry()
                    delay = self._calculate_backoff_delay(attempt)
                    logger.info(
                        "Retrying request %s in %.2fs (attempt %d/%d)",
                        request.request_id,
                        delay,
                        attempt + 1,
                        max_attempts,
                    )
                    time.sleep(delay)
                else:
                    break

        self._record_failure(last_exception)
        sanitized_err_msg = sanitize_text(str(last_exception))
        status_code: Optional[int] = getattr(last_exception, "code", None)
        logger.error(
            "Gemini request %s exhausted all retries or encountered permanent failure: %s",
            request.request_id,
            sanitized_err_msg,
        )

        if isinstance(last_exception, errors.APIError):
            raise last_exception
        raise GeminiAPIError(
            f"Gemini API call failed: {sanitized_err_msg}",
            status_code=status_code,
            original_exception=last_exception,
        ) from last_exception

    def _is_retryable_error(self, exc: Exception) -> bool:
        """Determine whether an exception is transient and eligible for retry.

        Args:
            exc: Caught exception instance.

        Returns:
            True if exception is retryable, False otherwise.
        """
        if isinstance(exc, errors.ClientError):
            return getattr(exc, "code", None) == 429

        if isinstance(exc, errors.ServerError):
            return True

        if isinstance(exc, errors.APIError):
            code = getattr(exc, "code", None)
            if code == 429 or (isinstance(code, int) and 500 <= code < 600):
                return True
            return False

        if isinstance(exc, (TimeoutError, ConnectionError, OSError)):
            return True

        msg = str(exc).lower()
        transient_keywords = (
            "429",
            "resource exhausted",
            "rate limit",
            "quota",
            "overloaded",
            "unavailable",
            "temporarily unavailable",
            "timeout",
            "timed out",
            "connection reset",
            "service unavailable",
            "bad gateway",
            "gateway timeout",
        )
        return any(keyword in msg for keyword in transient_keywords)

    def _assess_confidence_and_limitations(
        self,
        request: AnalysisRequest,
        response: Any,
    ) -> tuple[str, list[str]]:
        """Synthesize qualitative confidence note and limitations list.

        Args:
            request: The processed AnalysisRequest.
            response: The returned GenerateContentResponse from Google GenAI SDK.

        Returns:
            Tuple of (confidence_note, list_of_limitations).
        """
        limitations: list[str] = []

        is_image = request.analysis_type in (
            AnalysisType.IMAGE,
            AnalysisType.IMAGE_WITH_CONTEXT,
        )

        if is_image:
            limitations.append(
                "Analysis based on 2D screen capture; fine-grained, dynamic, or occluded UI details may be degraded."
            )

        if request.context_documents:
            limitations.append(
                f"Analysis conditioned on {len(request.context_documents)} supplied reference context document(s)."
            )

        finish_reason: Optional[str] = None
        if hasattr(response, "candidates") and response.candidates:
            candidate = response.candidates[0]
            finish_reason = getattr(candidate, "finish_reason", None)
            if finish_reason:
                fr_str = str(finish_reason).upper()
                if "MAX_TOKENS" in fr_str or fr_str == "2":
                    limitations.append(
                        "Response was truncated because max_output_tokens limit was reached."
                    )
                elif "SAFETY" in fr_str or fr_str == "3":
                    limitations.append(
                        "Generation was halted or filtered due to safety policy thresholds."
                    )
                elif "RECITATION" in fr_str or fr_str == "4":
                    limitations.append(
                        "Generation was flagged for recitation of copyrighted or training data."
                    )

            safety_ratings = getattr(candidate, "safety_ratings", None)
            if safety_ratings:
                for rating in safety_ratings:
                    if getattr(rating, "blocked", False):
                        category = getattr(rating, "category", "Safety Policy")
                        limitations.append(f"Content partially restricted by category: {category}")

        fr_upper = str(finish_reason).upper() if finish_reason else ""
        if "MAX_TOKENS" in fr_upper or "SAFETY" in fr_upper:
            confidence_note = (
                "Moderate-low confidence: generation completed under constrained conditions (truncation or policy)."
            )
        elif is_image:
            confidence_note = (
                "High confidence: visual UI elements identified under nominal conditions."
            )
        else:
            confidence_note = (
                "High confidence: text reasoning completed under nominal conditions."
            )

        return confidence_note, limitations

    def _calculate_backoff_delay(self, attempt: int) -> float:
        """Calculate exponential backoff delay with jitter.

        Args:
            attempt: Attempt counter (1-indexed).

        Returns:
            Delay in seconds, bounded by max_timeout.
        """
        base = 2.0 ** (attempt - 1)
        jitter = random.uniform(0.1, max(0.2, 0.5 * base))
        delay = base + jitter
        return min(delay, self._config.max_timeout)

    def _compute_cache_key(self, request: AnalysisRequest) -> Optional[str]:
        """Generate deterministic hash key for text analysis caching.

        Args:
            request: AnalysisRequest to hash.

        Returns:
            SHA-256 hex digest string, or None if request is not cacheable.
        """
        if request.analysis_type not in (AnalysisType.TEXT, AnalysisType.TEXT_WITH_CONTEXT):
            return None
        if not request.text_content:
            return None

        hasher = hashlib.sha256()
        hasher.update(request.analysis_type.value.encode("utf-8"))
        hasher.update(b"|")
        hasher.update(self._config.model_name.encode("utf-8"))
        hasher.update(b"|")
        hasher.update(str(self._config.temperature).encode("utf-8"))
        hasher.update(b"|")
        hasher.update((request.custom_prompt or "").encode("utf-8"))
        hasher.update(b"|")
        for doc in request.context_documents:
            hasher.update(doc.encode("utf-8"))
            hasher.update(b"|")
        hasher.update(request.text_content.encode("utf-8"))
        return hasher.hexdigest()

    def _record_success(self, latency_ms: float, token_count: Optional[int]) -> None:
        """Record successful request telemetry."""
        with self._stats_lock:
            self._successful_requests += 1
            self._total_latency_ms += latency_ms
            if latency_ms < self._min_latency_ms:
                self._min_latency_ms = latency_ms
            if latency_ms > self._max_latency_ms:
                self._max_latency_ms = latency_ms
            if token_count:
                self._total_tokens += token_count

    def _record_retry(self) -> None:
        """Record retry attempt counter."""
        with self._stats_lock:
            self._retry_count += 1

    def _record_cache_hit(self, latency_ms: float) -> None:
        """Record cache hit telemetry."""
        with self._stats_lock:
            self._cache_hits += 1
            self._cached_requests += 1
            self._successful_requests += 1
            self._total_latency_ms += latency_ms
            if latency_ms < self._min_latency_ms:
                self._min_latency_ms = latency_ms

    def _record_failure(self, exc: Optional[Exception]) -> None:
        """Record request failure telemetry."""
        with self._stats_lock:
            self._failed_requests += 1
            err_name = type(exc).__name__ if exc else "UnknownError"
            self._error_counts[err_name] = self._error_counts.get(err_name, 0) + 1
            self._last_error = sanitize_text(str(exc)) if exc else "Unknown error"

    def get_diagnostics(self) -> dict[str, Any]:
        """Return operational statistics about API calls, latencies, and errors.

        Returns:
            Dictionary containing metrics for monitoring and health reporting.
        """
        with self._stats_lock:
            avg_latency = (
                round(self._total_latency_ms / self._successful_requests, 2)
                if self._successful_requests > 0
                else 0.0
            )
            min_lat = (
                round(self._min_latency_ms, 2)
                if self._min_latency_ms != float("inf")
                else 0.0
            )
            return {
                "model_name": self._config.model_name,
                "total_requests": self._total_requests,
                "successful_requests": self._successful_requests,
                "failed_requests": self._failed_requests,
                "retry_count": self._retry_count,
                "cached_requests": self._cached_requests,
                "cache_hits": self._cache_hits,
                "cache_misses": self._cache_misses,
                "cache_size": len(self._cache),
                "average_latency_ms": avg_latency,
                "min_latency_ms": min_lat,
                "max_latency_ms": round(self._max_latency_ms, 2),
                "total_latency_ms": round(self._total_latency_ms, 2),
                "total_tokens_consumed": self._total_tokens,
                "error_counts": dict(self._error_counts),
                "last_error": self._last_error,
                "last_request_timestamp": self._last_request_timestamp,
                "is_shutdown": self._is_shutdown,
            }

    def shutdown(self) -> None:
        """Release all gateway resources and close client sessions."""
        with self._stats_lock:
            if self._is_shutdown:
                return
            self._is_shutdown = True

        logger.info("Shutting down GeminiGateway...")
        self._cache.clear()
        try:
            if hasattr(self._client, "close"):
                self._client.close()
        except Exception as exc:
            logger.warning("Error encountered while closing Gemini client session: %s", exc)

    def __enter__(self) -> GeminiGateway:
        """Context manager entry."""
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        """Context manager exit releasing resources."""
        self.shutdown()
