"""
Общий конфигурационный файл для проекта VNDB
"""
import os
import logging
from typing import Dict, Any

# --- Настройки логирования ---
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler('vndb.log', encoding='utf-8')
    ]
)
logger = logging.getLogger(__name__)

# --- Настройки БД ---
DB_CONFIG: Dict[str, Any] = {
    'host': os.getenv('DB_HOST', 'localhost'),
    'port': os.getenv('DB_PORT', '5432'),
    'database': os.getenv('DB_NAME', 'postgres'),
    'user': os.getenv('DB_USER', 'postgres'),
    'password': os.getenv('DB_PASSWORD', 'mysecretpassword')
}

# --- Настройки LLM ---
MODEL_NAME = "google/embeddinggemma-300m"
VECTOR_DIM = 768

# --- Настройки валидации ---
MAX_QUERY_LENGTH = 1000  # Максимальная длина поискового запроса
MAX_TITLE_LENGTH = 500   # Максимальная длина названия
MAX_SUMMARY_LENGTH = 10000  # Максимальная длина описания
MAX_TAG_LENGTH = 100     # Максимальная длина тега
MAX_URL_LENGTH = 2048    # Максимальная длина URL
MIN_LIMIT = 1           # Минимальное количество результатов
MAX_LIMIT = 50          # Максимальное количество результатов

# --- Настройки пула соединений БД ---
DB_POOL_MIN_CONN = 2
DB_POOL_MAX_CONN = 10

# --- Настройки VNDB API ---
# ВАРИАНТ 1: Укажите токен прямо здесь (для разработки)
VNDB_API_TOKEN = "7s9y-yf9mj-6zyjn-8jif-3pmzo-hzft8-hgqe"

# ВАРИАНТ 2: Используйте переменную окружения (рекомендуется для продакшена)
# Установите: export VNDB_API_TOKEN="ваш_токен" (Linux/Mac)
# Или: set VNDB_API_TOKEN=ваш_токен (Windows)
#VNDB_API_TOKEN = os.getenv('VNDB_API_TOKEN', None)  # Токен для официального VNDB API (опционально)

# Включить использование официального API (если токен указан)
# Установите: export VNDB_USE_OFFICIAL_API="true" (Linux/Mac)
# Или: set VNDB_USE_OFFICIAL_API=true (Windows)
#VNDB_USE_OFFICIAL_API = os.getenv('VNDB_USE_OFFICIAL_API', 'false').lower() == 'true'
VNDB_USE_OFFICIAL_API = True

# Автоматически обновлять данные с VNDB при каждом запросе
VNDB_AUTO_UPDATE = True

