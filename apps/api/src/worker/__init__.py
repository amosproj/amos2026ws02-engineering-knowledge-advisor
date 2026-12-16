import asyncio
import threading


async def pause_worker(stopping: threading.Event, seconds: float) -> None:
    """Sleep, but wake up as soon as the worker is asked to stop."""
    await asyncio.to_thread(stopping.wait, seconds)
