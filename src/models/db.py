from functools import lru_cache

from supabase import Client, ClientOptions, create_client

from config import Config


class SupabaseConfigurationError(Exception):
    pass


@lru_cache(maxsize=1)
def get_supabase_client() -> Client:
    if not Config.SUPABASE_URL or not Config.SUPABASE_SECRET_KEY:
        raise SupabaseConfigurationError("Set SUPABASE_URL and SUPABASE_SECRET_KEY.")

    return create_client(
        Config.SUPABASE_URL,
        Config.SUPABASE_SECRET_KEY,
        options=ClientOptions(auto_refresh_token=False, persist_session=False),
    )
