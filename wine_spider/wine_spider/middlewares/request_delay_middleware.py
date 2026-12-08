import asyncio


class RequestDelayMiddleware:
    async def process_request(self, request, spider=None):
        delay = request.meta.get("delay_seconds")
        if delay:
            await asyncio.sleep(delay)
        return None
