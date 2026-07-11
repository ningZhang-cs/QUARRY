from dataclasses import dataclass
from typing import Optional
import openai
import os
import dotenv

dotenv.load_dotenv()


def optional_env(key: str) -> Optional[str]:
    return os.getenv(key)


def required_env(key: str) -> str:
    value = os.getenv(key)
    if value is None:
        raise Exception(f"Environment variable {key} is not set")
    return value


DIR_CONTAINING_FILE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@dataclass
class GlobalConfig:
    OPENAI_ORG: Optional[str] = optional_env("OPENAI_ORG")
    OPENAI_SECRET: str = optional_env("OPENAI_SECRET") or "dummy"


    OPENROUTER_API_KEY: str = optional_env("OPENROUTER_API_KEY") or "dummy"
    OPENROUTER_BASE_URL: str = os.getenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1")


    DEEPSEEK_API_KEY: str = optional_env("DEEPSEEK_API_KEY") or "dummy"
    DEEPSEEK_BASE_URL: str = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1")
    DEEPSEEK_MODEL: str = os.getenv("DEEPSEEK_MODEL", "deepseek-chat")

    ROOT_DIR = DIR_CONTAINING_FILE


    PROJECTS_ROOT: str = os.getenv("PROJECTS_ROOT", os.path.join(DIR_CONTAINING_FILE, "coq-projects"))

    LOG_DIR: str = os.getenv("LOG_DIR", DIR_CONTAINING_FILE + "/results_and_logs")
    LOG_LEVEL: str = os.getenv("LOG_LEVEL", "WARNING")
    LOG_FILE: str = os.getenv("LOG_FILE", "logs")
    LOG_LEVELS_FILE: str = os.getenv("LOG_LEVELS_FILE", "log_levels.yaml")


CONFIG = GlobalConfig()

if CONFIG.OPENAI_ORG:
    openai.organization = CONFIG.OPENAI_ORG

openai.api_key = CONFIG.OPENAI_SECRET

os.makedirs(CONFIG.LOG_DIR, exist_ok=True)
