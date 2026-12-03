"""Hold a request for `request.meta["delay_seconds"]` before it is downloaded, without
blocking other requests. Used to back off retries of requests a site rejects for a while."""
import asyncio


class RequestDelayMiddleware:
    async def process_request(self, request, spider=None):
        delay = request.meta.get("delay_seconds")
        if delay:
            await asyncio.sleep(delay)
        return None
