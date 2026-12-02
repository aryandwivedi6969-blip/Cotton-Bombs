import os
from dotenv import load_dotenv

env_path = os.path.join(os.path.dirname(__file__), ".env")
load_dotenv(dotenv_path=env_path)
load_dotenv()

SUPABASE_URL: str = os.getenv("SUPABASE_URL", "")
SUPABASE_KEY: str = os.getenv("SUPABASE_KEY", "")

# Mode is "supabase" when real credentials are present, otherwise "local".
# In local mode a SQLite-backed client with the same fluent API is used,
# so the routers need no changes. See local_db.py.
if SUPABASE_URL and SUPABASE_KEY and SUPABASE_URL.startswith("http"):
    try:
        from supabase import create_client, Client  # noqa: F401

        supabase: Client = create_client(SUPABASE_URL, SUPABASE_KEY)
        MODE = "supabase"
    except Exception as e:
        print(f"Warning: could not create Supabase client ({e}). "
              "Falling back to local SQLite store.")
        supabase = None
else:
    supabase = None

if supabase is None:
    import local_db

    local_db.init_db()
    supabase = local_db.LocalClient()
    MODE = "local"
