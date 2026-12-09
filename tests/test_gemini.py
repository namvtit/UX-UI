"""Comprehensive test suite for Gemini AI Gateway module."""

from __future__ import annotations

import os
import time
from unittest.mock import MagicMock, patch

import pytest
from google.genai import errors, types

from black_assistant.gemini import (
    DEFAULT_IMAGE_PROMPT,
    DEFAULT_TEXT_PROMPT,
    REFERENCE_CONTEXT_HEADER,
    AnalysisRequest,
    AnalysisResponse,
    AnalysisType,
    GeminiAPIError,
    GeminiConfig,
    GeminiGateway,
    GeminiGatewayError,
    LRUCache,
)


class TestGeminiConfig:
    """Tests for GeminiConfig validation and behavior."""

    def test_default_config_with_explicit_key(self) -> None:
        """Config initializes with specified key and proper defaults."""
        config = GeminiConfig(api_key="test-key-12345")
        assert config.api_key == "test-key-12345"
        assert config.model_name == "gemini-2.0-flash"
        assert config.max_retries == 3
        assert config.base_timeout == 30.0
        assert config.max_timeout == 120.0
        assert config.temperature == 0.3
        assert config.max_output_tokens == 4096
        assert config.enable_caching is True

    def test_config_reads_env_var(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Config picks up GEMINI_API_KEY from environment."""
        monkeypatch.setenv("GEMINI_API_KEY", "env-secret-api-key")
        config = GeminiConfig()
        assert config.api_key == "env-secret-api-key"

    def test_config_explicit_key_overrides_env_var(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Explicit key takes precedence over environment variable."""
        monkeypatch.setenv("GEMINI_API_KEY", "env-secret-key")
        config = GeminiConfig(api_key="explicit-key")
        assert config.api_key == "explicit-key"

    def test_config_repr_masks_api_key(self) -> None:
        """String representation of config never exposes raw secret API key."""
        config = GeminiConfig(api_key="AIzaSyVerySecretKey1234567890")
        repr_str = repr(config)
        assert "AIzaSyVerySecretKey1234567890" not in repr_str
        assert "AIza...7890" in repr_str or "***" in repr_str

    def test_config_custom_parameters(self) -> None:
        """Custom configuration parameters are stored properly."""
        config = GeminiConfig(
            api_key="custom-key",
            model_name="gemini-2.5-pro",
            max_retries=5,
            base_timeout=15.0,
            max_timeout=60.0,
            temperature=0.7,
            max_output_tokens=2048,
            enable_caching=False,
        )
        assert config.model_name == "gemini-2.5-pro"
        assert config.max_retries == 5
        assert config.base_timeout == 15.0
        assert config.max_timeout == 60.0
        assert config.temperature == 0.7
        assert config.max_output_tokens == 2048
        assert config.enable_caching is False


class TestAnalysisModels:
    """Tests for AnalysisType, AnalysisRequest, and AnalysisResponse data models."""

    def test_analysis_type_enum_values(self) -> None:
        """Enum members have correct values matching specifications."""
        assert AnalysisType.IMAGE == "IMAGE"
        assert AnalysisType.TEXT == "TEXT"
        assert AnalysisType.IMAGE_WITH_CONTEXT == "IMAGE_WITH_CONTEXT"
        assert AnalysisType.TEXT_WITH_CONTEXT == "TEXT_WITH_CONTEXT"

    def test_analysis_request_defaults(self) -> None:
        """AnalysisRequest sets automated UUID and timestamp defaults."""
        before = time.time()
        req = AnalysisRequest(analysis_type=AnalysisType.TEXT, text_content="hello world")
        after = time.time()

        assert req.request_id is not None
        assert len(req.request_id) > 10
        assert before <= req.created_at <= after
        assert req.context_documents == []
        assert req.custom_prompt is None
        assert req.image_data is None

    def test_analysis_response_model(self) -> None:
        """AnalysisResponse stores all fields with correct types."""
        resp = AnalysisResponse(
            request_id="req-123",
            content="Generated answer",
            model_used="gemini-2.0-flash",
            analysis_type="TEXT",
            latency_ms=123.45,
            token_count=88,
            confidence_note="High confidence",
            limitations=["Limitation 1"],
            raw_response={"foo": "bar"},
            cached=False,
        )
        assert resp.request_id == "req-123"
        assert resp.content == "Generated answer"
        assert resp.cached is False
        assert resp.token_count == 88
        assert resp.timestamp > 0


class TestLRUCache:
    """Tests for the thread-safe LRU cache."""

    def test_cache_put_and_get(self) -> None:
        """Basic put and get functionality."""
        cache = LRUCache(capacity=2)
        resp1 = AnalysisResponse(
            request_id="1", content="one", model_used="gemini", analysis_type="TEXT", latency_ms=10.0
        )
        resp2 = AnalysisResponse(
            request_id="2", content="two", model_used="gemini", analysis_type="TEXT", latency_ms=10.0
        )

        cache.put("k1", resp1)
        cache.put("k2", resp2)

        assert cache.get("k1") == resp1
        assert cache.get("k2") == resp2
        assert cache.get("missing") is None

    def test_cache_eviction_order(self) -> None:
        """Least recently used item is evicted when capacity is reached."""
        cache = LRUCache(capacity=2)
        resp1 = AnalysisResponse(
            request_id="1", content="one", model_used="gemini", analysis_type="TEXT", latency_ms=10.0
        )
        resp2 = AnalysisResponse(
            request_id="2", content="two", model_used="gemini", analysis_type="TEXT", latency_ms=10.0
        )
        resp3 = AnalysisResponse(
            request_id="3", content="three", model_used="gemini", analysis_type="TEXT", latency_ms=10.0
        )

        cache.put("k1", resp1)
        cache.put("k2", resp2)
        # Access k1 to make it most recently used
        _ = cache.get("k1")

        # Insert k3, which should evict k2
        cache.put("k3", resp3)

        assert cache.get("k1") is not None
        assert cache.get("k2") is None
        assert cache.get("k3") is not None

    def test_cache_clear(self) -> None:
        """Clearing cache removes all items."""
        cache = LRUCache(capacity=10)
        resp = AnalysisResponse(
            request_id="1", content="c", model_used="gemini", analysis_type="TEXT", latency_ms=10.0
        )
        cache.put("k1", resp)
        assert len(cache) == 1
        cache.clear()
        assert len(cache) == 0
        assert cache.get("k1") is None


class TestGeminiGatewayPromptAndContents:
    """Tests for prompt generation and content list building."""

    @pytest.fixture
    def gateway(self) -> GeminiGateway:
        """Fixture providing a gateway with a dummy client."""
        mock_client = MagicMock()
        config = GeminiConfig(api_key="test-api-key")
        return GeminiGateway(config=config, client=mock_client)

    def test_missing_api_key_raises_error(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Instantiating gateway with no API key raises ValueError."""
        monkeypatch.delenv("GEMINI_API_KEY", raising=False)
        config = GeminiConfig(api_key="")
        with pytest.raises(ValueError, match="Gemini API key is required"):
            GeminiGateway(config=config)

    def test_build_prompt_default_image(self, gateway: GeminiGateway) -> None:
        """Default image prompt is used when custom prompt is omitted."""
        req = AnalysisRequest(
            analysis_type=AnalysisType.IMAGE,
            image_data=b"fake-image-bytes",
        )
        prompt = gateway._build_prompt(req)
        assert prompt == DEFAULT_IMAGE_PROMPT

    def test_build_prompt_default_text(self, gateway: GeminiGateway) -> None:
        """Default text prompt is used when custom prompt is omitted."""
        req = AnalysisRequest(
            analysis_type=AnalysisType.TEXT,
            text_content="some text",
        )
        prompt = gateway._build_prompt(req)
        assert prompt == DEFAULT_TEXT_PROMPT

    def test_build_prompt_with_custom_prompt(self, gateway: GeminiGateway) -> None:
        """Custom prompt replaces the default prompt."""
        req = AnalysisRequest(
            analysis_type=AnalysisType.TEXT,
            text_content="some text",
            custom_prompt="Summarize in 3 bullet points.",
        )
        prompt = gateway._build_prompt(req)
        assert prompt == "Summarize in 3 bullet points."

    def test_build_prompt_with_context_documents(self, gateway: GeminiGateway) -> None:
        """Context documents are prepended with Reference Context header."""
        req = AnalysisRequest(
            analysis_type=AnalysisType.TEXT_WITH_CONTEXT,
            text_content="content",
            context_documents=["Doc 1 info", "Doc 2 info"],
            custom_prompt="Explain relation",
        )
        prompt = gateway._build_prompt(req)
        assert prompt.startswith(f"{REFERENCE_CONTEXT_HEADER}:")
        assert "Doc 1 info" in prompt
        assert "Doc 2 info" in prompt
        assert prompt.endswith("Explain relation")

    def test_build_contents_for_image(self, gateway: GeminiGateway) -> None:
        """Image analysis contents include types.Part and prompt string."""
        req = AnalysisRequest(
            analysis_type=AnalysisType.IMAGE,
            image_data=b"fake-png-data",
        )
        contents = gateway._build_contents(req)
        assert len(contents) == 2
        assert isinstance(contents[0], types.Part)
        assert contents[0].inline_data is not None
        assert contents[0].inline_data.data == b"fake-png-data"
        assert contents[1] == DEFAULT_IMAGE_PROMPT

    def test_build_contents_for_text(self, gateway: GeminiGateway) -> None:
        """Text analysis contents include prompt and text content."""
        req = AnalysisRequest(
            analysis_type=AnalysisType.TEXT,
            text_content="Sample log extract",
        )
        contents = gateway._build_contents(req)
        assert len(contents) == 2
        assert contents[0] == DEFAULT_TEXT_PROMPT
        assert contents[1] == "Sample log extract"

    def test_build_contents_missing_image_raises_error(self, gateway: GeminiGateway) -> None:
        """Missing image_data raises ValueError during contents construction."""
        req = AnalysisRequest(analysis_type=AnalysisType.IMAGE, image_data=None)
        with pytest.raises(ValueError, match="image_data is required"):
            gateway._build_contents(req)

    def test_build_contents_missing_text_raises_error(self, gateway: GeminiGateway) -> None:
        """Missing text_content raises ValueError during contents construction."""
        req = AnalysisRequest(analysis_type=AnalysisType.TEXT, text_content=None)
        with pytest.raises(ValueError, match="text_content is required"):
            gateway._build_contents(req)


class TestGeminiGatewayExecution:
    """Tests for gateway execution, retry mechanism, caching, and diagnostics."""

    @pytest.fixture
    def mock_genai_client(self) -> MagicMock:
        """Fixture producing a mock genai.Client."""
        client = MagicMock()
        mock_response = MagicMock()
        mock_response.text = "This is a detailed analysis of the interface."
        mock_response.usage_metadata.total_token_count = 142
        mock_candidate = MagicMock()
        mock_candidate.finish_reason = "STOP"
        mock_candidate.safety_ratings = []
        mock_response.candidates = [mock_candidate]
        mock_response.model_dump.return_value = {"candidates": [], "usage_metadata": {"total_token_count": 142}}
        client.models.generate_content.return_value = mock_response
        return client

    def test_analyze_image_success(self, mock_genai_client: MagicMock) -> None:
        """Successful image analysis returns structured AnalysisResponse."""
        config = GeminiConfig(api_key="test-api-key")
        gateway = GeminiGateway(config=config, client=mock_genai_client)

        resp = gateway.analyze_image(
            image_data=b"fake-image-bytes",
            prompt="Detect error dialogs",
        )

        assert isinstance(resp, AnalysisResponse)
        assert resp.content == "This is a detailed analysis of the interface."
        assert resp.model_used == "gemini-2.0-flash"
        assert resp.analysis_type == AnalysisType.IMAGE.value
        assert resp.token_count == 142
        assert resp.cached is False
        assert resp.latency_ms >= 0.0
        assert any("2D screen capture" in lim for lim in resp.limitations)
        assert resp.confidence_note is not None

        # Verify call to SDK
        mock_genai_client.models.generate_content.assert_called_once()
        args, kwargs = mock_genai_client.models.generate_content.call_args
        assert kwargs["model"] == "gemini-2.0-flash"

    def test_analyze_image_with_context(self, mock_genai_client: MagicMock) -> None:
        """analyze_image with context sets AnalysisType.IMAGE_WITH_CONTEXT."""
        config = GeminiConfig(api_key="test-api-key")
        gateway = GeminiGateway(config=config, client=mock_genai_client)

        resp = gateway.analyze_image(
            image_data=b"fake-image-bytes",
            prompt="Check UI against spec",
            context=["Specification document text"],
        )

        assert resp.analysis_type == AnalysisType.IMAGE_WITH_CONTEXT.value

    def test_analyze_image_empty_bytes_raises_error(self, mock_genai_client: MagicMock) -> None:
        """Passing empty image data raises ValueError."""
        config = GeminiConfig(api_key="test-api-key")
        gateway = GeminiGateway(config=config, client=mock_genai_client)

        with pytest.raises(ValueError, match="image_data cannot be empty"):
            gateway.analyze_image(b"")

    def test_analyze_text_success_and_caching(self, mock_genai_client: MagicMock) -> None:
        """Text analysis caches response; repeat query returns cached copy."""
        config = GeminiConfig(api_key="test-api-key", enable_caching=True)
        gateway = GeminiGateway(config=config, client=mock_genai_client)

        # First invocation (cache miss)
        resp1 = gateway.analyze_text(text="Analyze this traceback", prompt="Explain root cause")
        assert resp1.cached is False
        assert mock_genai_client.models.generate_content.call_count == 1

        # Second invocation (cache hit)
        resp2 = gateway.analyze_text(text="Analyze this traceback", prompt="Explain root cause")
        assert resp2.cached is True
        assert resp2.content == resp1.content
        assert resp2.request_id != resp1.request_id  # Unique ID per request
        # SDK should not have been called a second time
        assert mock_genai_client.models.generate_content.call_count == 1

        # Verify diagnostics reflect cache hit
        diag = gateway.get_diagnostics()
        assert diag["total_requests"] == 2
        assert diag["cache_hits"] == 1
        assert diag["cache_misses"] == 1
        assert diag["cached_requests"] == 1

    def test_analyze_text_empty_string_raises_error(self, mock_genai_client: MagicMock) -> None:
        """Passing empty or whitespace text raises ValueError."""
        config = GeminiConfig(api_key="test-api-key")
        gateway = GeminiGateway(config=config, client=mock_genai_client)

        with pytest.raises(ValueError, match="text cannot be empty"):
            gateway.analyze_text("   ")

    def test_retry_on_transient_error(self, mock_genai_client: MagicMock) -> None:
        """Transient errors trigger exponential retry before succeeding."""
        config = GeminiConfig(api_key="test-api-key", max_retries=2, base_timeout=5.0)
        gateway = GeminiGateway(config=config, client=mock_genai_client)

        # Simulate 1 transient ServerError, then success
        error_response = errors.ServerError(503, {"error": {"message": "Service Unavailable"}})
        success_response = MagicMock()
        success_response.text = "Recovered result"
        success_response.usage_metadata.total_token_count = 50
        success_response.candidates = []
        success_response.model_dump.return_value = {}

        mock_genai_client.models.generate_content.side_effect = [
            error_response,
            success_response,
        ]

        with patch("time.sleep", return_value=None) as mock_sleep:
            resp = gateway.analyze_text("Some text")

        assert resp.content == "Recovered result"
        assert mock_genai_client.models.generate_content.call_count == 2
        assert mock_sleep.call_count == 1

        diag = gateway.get_diagnostics()
        assert diag["retry_count"] == 1
        assert diag["successful_requests"] == 1

    def test_permanent_error_fails_immediately_without_retry(self, mock_genai_client: MagicMock) -> None:
        """Non-retryable client errors (like 400 Bad Request) fail immediately."""
        config = GeminiConfig(api_key="test-api-key", max_retries=3)
        gateway = GeminiGateway(config=config, client=mock_genai_client)

        # 400 Bad Request is permanent
        bad_req_error = errors.ClientError(400, {"error": {"message": "Invalid argument"}})
        mock_genai_client.models.generate_content.side_effect = bad_req_error

        with patch("time.sleep", return_value=None) as mock_sleep:
            with pytest.raises(errors.ClientError):
                gateway.analyze_text("Some query")

        # Must not retry permanent errors
        assert mock_genai_client.models.generate_content.call_count == 1
        assert mock_sleep.call_count == 0

        diag = gateway.get_diagnostics()
        assert diag["failed_requests"] == 1
        assert diag["retry_count"] == 0

    def test_retries_exhausted_raises_error(self, mock_genai_client: MagicMock) -> None:
        """When retries are exhausted on transient errors, error is raised."""
        config = GeminiConfig(api_key="test-api-key", max_retries=2)
        gateway = GeminiGateway(config=config, client=mock_genai_client)

        server_error = errors.ServerError(500, {"error": {"message": "Internal error"}})
        mock_genai_client.models.generate_content.side_effect = server_error

        with patch("time.sleep", return_value=None):
            with pytest.raises(errors.ServerError):
                gateway.analyze_text("Some query")

        # 1 initial attempt + 2 retries = 3 attempts total
        assert mock_genai_client.models.generate_content.call_count == 3

        diag = gateway.get_diagnostics()
        assert diag["failed_requests"] == 1
        assert diag["retry_count"] == 2

    def test_shutdown_and_post_shutdown_behavior(self, mock_genai_client: MagicMock) -> None:
        """Shutdown closes client, clears cache, and prevents subsequent calls."""
        config = GeminiConfig(api_key="test-api-key")
        gateway = GeminiGateway(config=config, client=mock_genai_client)

        # Successful query first
        gateway.analyze_text("Pre-shutdown query")
        assert len(gateway.get_diagnostics()) > 0

        gateway.shutdown()
        assert gateway.get_diagnostics()["is_shutdown"] is True
        mock_genai_client.close.assert_called_once()

        # Subsequent queries must raise RuntimeError
        with pytest.raises(RuntimeError, match="GeminiGateway has been shut down"):
            gateway.analyze_text("Post-shutdown query")

    def test_context_manager_support(self, mock_genai_client: MagicMock) -> None:
        """Gateway functions as a context manager and shuts down on exit."""
        config = GeminiConfig(api_key="test-api-key")
        with GeminiGateway(config=config, client=mock_genai_client) as gateway:
            assert gateway.get_diagnostics()["is_shutdown"] is False

        mock_genai_client.close.assert_called_once()
