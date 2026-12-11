"""Default configuration constants for llmopenfinance.

Every value can be overridden by a CLI option or an environment variable;
see ``docs/usage.md`` for the full list.
"""

from datetime import timedelta, timezone
from pathlib import Path

# --- LLM providers (everything else lives in pyllmrouter) -----------------------
DEFAULT_PROVIDER = "auto"  # pyllmrouter picks the first usable provider (or LLMROUTER_PROVIDER)
LLM_TEMPERATURE = 0.2  # low: the answers quote numbers from tools; backends without the knob ignore it
LOCAL_PROVIDERS = frozenset({"ollama", "llamacpp"})  # run on this machine: no financial data leaves it

# --- Pluggy ------------------------------------------------------------------
PLUGGY_API_URL = "https://api.pluggy.ai"
# The URL in Pluggy's dashboard sample (cdn.pluggy.ai/connect/v2/...) returns 404; pin a published build.
PLUGGY_CONNECT_JS = "https://cdn.pluggy.ai/pluggy-connect/v2.11.0/pluggy-connect.js"
MEU_PLUGGY_CONNECTOR_ID = 200
PLUGGY_API_KEY_TTL_SECONDS = 110 * 60  # API keys live 2 h; refresh with a 10 min margin
PLUGGY_PAGE_SIZE = 500

# --- Teller (North America) -----------------------------------------------------
OPEN_FINANCE_PROVIDERS = ("pluggy", "teller")
TELLER_API_URL = "https://api.teller.io"
TELLER_CONNECT_JS = "https://cdn.teller.io/connect/connect.js"
TELLER_ENVIRONMENTS = ("sandbox", "development", "production")
TELLER_PAGE_SIZE = 250

# --- Environment variable names ----------------------------------------------
ENV_PLUGGY_CLIENT_ID = "PLUGGY_USERNAME"
ENV_PLUGGY_CLIENT_SECRET = "PLUGGY_PASSWORD"
ENV_PLUGGY_ITEM_IDS = "PLUGGY_ITEM_IDS"
ENV_TELLER_APPLICATION_ID = "TELLER_APPLICATION_ID"
ENV_TELLER_CERT_PATH = "TELLER_CERT_PATH"
ENV_TELLER_KEY_PATH = "TELLER_KEY_PATH"
ENV_TELLER_ENVIRONMENT = "TELLER_ENVIRONMENT"
ENV_HOME = "LLMOPENFINANCE_HOME"
ENV_CONFIG = "LLMOPENFINANCE_CONFIG"
ENV_LOAD_ENV = "LLMOPENFINANCE_LOAD_ENV"
ENV_OPEN_FINANCE = "LLMOPENFINANCE_OPEN_FINANCE"
ENV_DB_PATH = "LLMOPENFINANCE_DB"
ENV_PROVIDER = "LLMOPENFINANCE_PROVIDER"
ENV_LANG = "LLMOPENFINANCE_LANG"

# --- Language ----------------------------------------------------------------
DEFAULT_LANGUAGE = "pt-BR"
SUPPORTED_LANGUAGES = ("pt-BR", "en")

# --- Web chat (``llmopenfinance server``) -----------------------------------------
DEFAULT_WEB_HOST = "127.0.0.1"
DEFAULT_WEB_PORT = 8000
DEFAULT_WEB_THREADS = 4

# --- Local storage -----------------------------------------------------------
DEFAULT_DB_PATH = Path.home() / ".llmopenfinance" / "finance.duckdb"

# --- Assistant behaviour -----------------------------------------------------
MAX_TOOL_ROUNDS = 6
TOOL_ROW_LIMIT = 100
TOOL_RESULT_MAX_CHARS = 12000
SQL_TIMEOUT_SECONDS = 5.0

# Brazil has had no daylight-saving time since 2019 — a fixed offset avoids needing tzdata on Windows.
BRT = timezone(timedelta(hours=-3), "BRT")
