"""Authenticated reverse proxy to a local llama-swap instance.

llama-swap runs on the admin's laptop and is exposed on this server
through a reverse SSH tunnel (127.0.0.1 only). This view checks the
user's access level and, if allowed, forwards the request to the
tunnel and streams the response back (LLM replies arrive as SSE
streams, so we must not buffer them).
"""

import logging

import requests
from django.conf import settings
from django.http import (
    HttpResponse,
    HttpResponseBase,
    HttpResponseForbidden,
    HttpResponseServerError,
    StreamingHttpResponse,
)
from django.shortcuts import redirect
from django.urls import reverse

from llm.models import user_can_access_llm

logger = logging.getLogger(__name__)

# Headers we must not forward to the upstream service
HOP_BY_HOP_HEADERS = {
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailers",
    "transfer-encoding",
    "upgrade",
    "host",
    "cookie",
    # Don't forward: we don't relay Content-Encoding back to the browser,
    # so upstream must send uncompressed (identity) bodies.
    "accept-encoding",
}


def llm_proxy(request, remainder=""):
    """Proxy /blog/llm/<remainder> to the llama-swap tunnel."""
    if not request.user.is_authenticated:
        login_url = reverse("admin:login")
        return redirect(f"{login_url}?next={request.build_absolute_uri()}")

    if not user_can_access_llm(request.user):
        return HttpResponseForbidden("You do not have access to the LLM page.")

    target_url = f"{settings.LLAMA_SWAP_URL}/{remainder}"
    forward_headers = {
        k: v for k, v in request.headers.items() if k.lower() not in HOP_BY_HOP_HEADERS
    }

    try:
        upstream = requests.request(
            method=request.method,
            url=target_url,
            headers=forward_headers,
            data=request.body or None,
            stream=True,
            allow_redirects=False,
            timeout=(5, None),  # 5s to connect, no read timeout (SSE)
        )
    except requests.ConnectionError:
        # 200 (not 502) so Cloudflare shows our message instead of its
        # generic error page; no-store so it never gets cached.
        offline = HttpResponse(
            """
            <html><body style="font-family: sans-serif; max-width: 40em;
                              margin: 4em auto;">
            <h1>LLM service offline</h1>
            <p>The reverse tunnel from the admin's machine is not running.
               Please try again later.</p>
            </body></html>
            """.strip()
        )
        offline["Cache-Control"] = "no-store"
        return offline
    except requests.RequestException:
        logger.exception(
            "LLM proxy: request to %s %s failed", request.method, target_url
        )
        return HttpResponseServerError("Failed to reach the LLM service.")

    def stream_content():
        try:
            # decode_content: requests advertises gzip/deflate itself, so
            # upstream may compress; decompress chunk-by-chunk before
            # relaying (we don't forward Content-Encoding to the browser).
            yield from upstream.iter_content(chunk_size=4096, decode_content=True)
        finally:
            upstream.close()

    response: HttpResponseBase
    if upstream.status_code >= 400 or "content-length" in upstream.headers:
        # Small error page or plain response: send as-is
        response = HttpResponse(
            upstream.content,
            status=upstream.status_code,
            content_type=upstream.headers.get("Content-Type"),
        )
    else:
        response = StreamingHttpResponse(stream_content(), status=upstream.status_code)
        response["Content-Type"] = upstream.headers.get(
            "Content-Type", "application/octet-stream"
        )

    # Forward location headers so relative redirects keep working
    if "location" in upstream.headers:
        response["Location"] = upstream.headers["location"]

    return response
