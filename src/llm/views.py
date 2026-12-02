"""Authenticated reverse proxy to a local llama-swap instance.

llama-swap runs on the admin's laptop and is exposed on this server
through a reverse SSH tunnel (127.0.0.1 only). This view checks the
user's access level and, if allowed, forwards the request to the
tunnel and streams the response back (LLM replies arrive as SSE
streams, so we must not buffer them).
"""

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
from django.views.decorators.csrf import csrf_exempt

from llm.models import user_can_access_llm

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


@csrf_exempt
def llm_proxy(request, remainder=""):
    """Proxy /blog/llm/<remainder> to the llama-swap tunnel.

    csrf_exempt: this is a reverse proxy - the llama-swap UI carries no
    Django CSRF token, so every POST (chat, API calls) would be aborted
    by the CSRF middleware. Authentication and access-level checks still
    apply here, and llama-swap enforces its own auth upstream.
    """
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
        return HttpResponseServerError("Failed to reach the LLM service.")

    def stream_content():
        try:
            # iter_content decodes gzip/deflate internally by default, so
            # the browser always receives plain bytes (we don't forward
            # Content-Encoding).
            yield from upstream.iter_content(chunk_size=4096)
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
