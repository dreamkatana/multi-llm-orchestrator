"""Optional LiteLLM transport. The local coordinator owns all reassignments."""
import os
from urllib.parse import urlsplit


def chat(endpoint, body, token):
    # Always pin the OpenAI-compatible provider and the configured destination.
    parts = urlsplit(endpoint.url)
    if not parts.path.endswith("/chat/completions") or parts.query:
        raise ValueError("LiteLLM needs a chat/completions URL without query parameters")
    if not token and parts.hostname not in ("localhost", "127.0.0.1", "::1"):
        raise ValueError("Remote LiteLLM endpoints require an explicit credential")
    os.environ["LITELLM_LOCAL_MODEL_COST_MAP"] = "True"
    os.environ["LITELLM_MODE"] = "PRODUCTION"
    import httpx
    import litellm
    from openai import OpenAI

    litellm.suppress_debug_info = True
    base = endpoint.url.removesuffix("/chat/completions")
    key = token or "loopback"
    with httpx.Client(timeout=endpoint.timeout, trust_env=False, follow_redirects=False) as http:
        client = OpenAI(api_key=key, base_url=base, http_client=http,
                        timeout=endpoint.timeout, max_retries=0)
        response = litellm.completion(
            model="openai/" + endpoint.model, api_base=base, api_key=key, client=client,
            **{name: value for name, value in body.items() if name != "model"},
            timeout=endpoint.timeout,
            num_retries=0, max_retries=0, caching=False, fallbacks=[],
        )
        return response.model_dump()
