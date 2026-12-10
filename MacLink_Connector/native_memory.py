"""Release macOS autoreleased objects created on threads that have no run loop."""
import contextlib


def native_pool():
    """Wrap one capture, input or permission operation.

    The capture worker, the permission checker and the asyncio thread never run an AppKit run
    loop, so nothing drains their autorelease pools. Without an explicit pool every object that
    CoreGraphics, TCC or Accessibility autoreleases stays alive until the thread exits, and a
    connector left running grows without bound.
    """
    try:
        import objc
    except ImportError:
        return contextlib.nullcontext()
    return objc.autorelease_pool()
