from ..errors import PublishError


def make_backend(name: str, state, account: str, headless: bool = True):
    """Imports lazily so the API backend never loads the browser stack."""
    if name == "api":
        from .api import ApiBackend
        return ApiBackend(state.api_credentials(account))
    if name == "browser":
        from .browser import BrowserBackend
        return BrowserBackend(state, account, headless=headless)
    raise PublishError("INVALID_BACKEND", "Backend must be browser or api.")
