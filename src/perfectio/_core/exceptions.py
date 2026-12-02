"""Core kernel exceptions."""


class Cancelled(BaseException):
    """PerfectIO cancellation; intentionally distinct from asyncio cancellation."""
