from app.extraction.adapters.api_json import ApiJsonAdapter
from app.extraction.adapters.base import AdapterContext, BaseAdapter
from app.extraction.adapters.html_static import HtmlStaticAdapter
from app.extraction.adapters.playwright_dynamic import PlaywrightDynamicAdapter
from app.extraction.types import ErrorCategory, ExtractionError

ADAPTER_REGISTRY: dict[str, type[BaseAdapter]] = {
    "api_json": ApiJsonAdapter,
    "html_static": HtmlStaticAdapter,
    "playwright_dynamic": PlaywrightDynamicAdapter,
}


def get_adapter(method: str) -> BaseAdapter:
    adapter_cls = ADAPTER_REGISTRY.get(method)
    if adapter_cls is None:
        raise ExtractionError(
            f"Unsupported extraction method '{method}'. Allowed: {', '.join(ADAPTER_REGISTRY)}",
            category=ErrorCategory.INVALID_CONFIGURATION,
            retryable=False,
        )
    return adapter_cls()


__all__ = [
    "ADAPTER_REGISTRY",
    "AdapterContext",
    "ApiJsonAdapter",
    "BaseAdapter",
    "HtmlStaticAdapter",
    "PlaywrightDynamicAdapter",
    "get_adapter",
]
