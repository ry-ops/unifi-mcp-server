# unifi_mcp/mcp_features.py
# MCP protocol features on top of the plain tool functions (3.11.0):
# - Elicitation: when a guarded call (forced delete, restart, power-cycle) needs a yes, a client that supports it
#   asks the user directly, in its own dialog, instead of the AI relaying a confirm code. Clients without elicitation
#   get the confirm code, as before. A decline or cancel changes nothing.
# - Progress: all_pages fetches report how many items they have so far, when the client asked for progress.
# - Tools run in a worker thread, so a slow console doesn't stall the server for other requests (HTTP transport).

import functools, inspect, threading
from typing import Any, Callable, Optional

import anyio
from pydantic import BaseModel, Field
from mcp import types
from mcp.server.fastmcp import Context

from unifi_mcp.guards import UniFiGuardError

_local = threading.local()


def report_progress(done: int, total: Optional[int] = None) -> None:
    """Called by the HTTP client between pages; sends a progress notification if this call has a listener."""
    callback = getattr(_local, "progress", None)
    if callback:
        try:
            callback(done, total)
        except Exception:  # progress is a courtesy; never fail the call over it
            pass


class Confirm(BaseModel):
    confirm: bool = Field(description="Go ahead with it.")


def _request_context(ctx: Optional[Context]) -> Any:
    try:
        return ctx.request_context if ctx is not None else None
    except (ValueError, LookupError):  # called outside an MCP request (tests, direct calls)
        return None


def can_elicit(ctx: Optional[Context]) -> bool:
    rc = _request_context(ctx)
    if rc is None:
        return False
    try:
        return rc.session.check_client_capability(types.ClientCapabilities(elicitation=types.ElicitationCapability()))
    except Exception:
        return False


def _progress_callback(ctx: Optional[Context]) -> Optional[Callable[[int, Optional[int]], None]]:
    rc = _request_context(ctx)
    if rc is None or not rc.meta or rc.meta.progressToken is None:
        return None
    return lambda done, total: anyio.from_thread.run(ctx.report_progress, done, total)


async def _run(fn: Callable[..., Any], kwargs: dict, ctx: Optional[Context]) -> Any:
    callback = _progress_callback(ctx)

    def job() -> Any:
        _local.progress = callback
        try:
            return fn(**kwargs)
        finally:
            _local.progress = None
    return await anyio.to_thread.run_sync(job)


def mcp_tool(fn: Callable[..., Any], elicit: bool = False) -> Callable[..., Any]:
    """fn as an async MCP tool: same arguments and description, run in a worker thread, with progress, and (elicit)
    a guarded call's confirmation asked of the user through the client when it can."""
    sig = inspect.signature(fn)

    @functools.wraps(fn)
    async def tool(ctx: Context, **kwargs: Any) -> Any:
        try:
            return await _run(fn, kwargs, ctx)
        except UniFiGuardError as e:
            # Only the first refusal of a call that sent no code; a wrong code still fails as before
            if not elicit or not e.code or kwargs.get(e.arg) is not None or not can_elicit(ctx):
                raise
            answer = await ctx.elicit(message=e.question, schema=Confirm)
            if answer.action == "accept" and answer.data.confirm:
                return await _run(fn, {**kwargs, e.arg: e.code}, ctx)
            raise UniFiGuardError(f"Not done: the user {'declined' if answer.action != 'cancel' else 'cancelled'} "
                                  f"when asked. {e.question}") from None

    params = list(sig.parameters.values()) + [inspect.Parameter("ctx", inspect.Parameter.KEYWORD_ONLY, annotation=Context)]
    tool.__signature__ = sig.replace(parameters=params)
    tool.__annotations__ = {**getattr(fn, "__annotations__", {}), "ctx": Context}
    tool.sync = fn  # the plain function, for callers outside MCP (tests)
    return tool
