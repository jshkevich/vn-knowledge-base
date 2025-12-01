import psycopg2
from sentence_transformers import SentenceTransformer
import json
import sys
import logging
from typing import Dict, Any

# Импорт конфигурации
from config import DB_CONFIG, MODEL_NAME, logger

# --- 2. Настройки LLM ---
try:
    logger.info(f"Загрузка LLM: {MODEL_NAME}...")
    model = SentenceTransformer(MODEL_NAME, device='cpu') 
    logger.info("LLM успешно загружена.")
except Exception as e:
    logger.critical(f"Ошибка загрузки SentenceTransformer/Gemma: {e}", exc_info=True)
    sys.exit(1)

# --- 3. Вспомогательные Функции ---

def get_db_connection():
    try:
        conn = psycopg2.connect(**DB_CONFIG)
        return conn
    except Exception as e:
        logger.error(f"Ошибка подключения к БД: {e}", exc_info=True)
        sys.exit(1)

def generate_embedding(text: str) -> str:
    """Генерирует вектор из текста и форматирует его для PostgreSQL (pgvector)."""
    embedding = model.encode(text, convert_to_tensor=False)
    return '[' + ','.join(map(str, embedding)) + ']'

def get_or_create_id(cursor, table_name: str, column_name: str, value: str) -> int:
    """Получает или создает ID для справочных таблиц."""
    # Безопасный список допустимых таблиц и колонок
    ALLOWED_TABLES = {'producers', 'tags'}
    ALLOWED_COLUMNS = {'name'}
    
    if table_name not in ALLOWED_TABLES or column_name not in ALLOWED_COLUMNS:
        raise ValueError(f"Недопустимое имя таблицы или колонки: {table_name}.{column_name}")
    
    cursor.execute(f"SELECT id FROM {table_name} WHERE {column_name} = %s;", (value,))
    result = cursor.fetchone()
    if result:
        return result[0]
    cursor.execute(f"INSERT INTO {table_name} ({column_name}) VALUES (%s) RETURNING id;", (value,))
    return cursor.fetchone()[0]


# --- 4. Основная Функция Загрузки (Используем только ЛОКАЛЬНЫЕ ДАННЫЕ) ---

def load_data(json_file: str):
    try:
        with open(json_file, 'r', encoding='utf-8') as f:
            vn_list = json.load(f)
    except FileNotFoundError:
        logger.error(f"Ошибка: Файл {json_file} не найден.")
        return
    except json.JSONDecodeError as e:
        logger.error(f"Ошибка парсинга JSON: {e}")
        return

    conn = get_db_connection()
    cursor = conn.cursor()
    
    logger.info(f"Начало загрузки {len(vn_list)} новелл...")
    
    success_count = 0
    error_count = 0
    
    for i, vn_data in enumerate(vn_list):
        title = vn_data.get('title', 'Unknown')
        logger.info(f"[{i+1}/{len(vn_list)}] Обработка: {title}...")
        
        try:
            # Проверка обязательных полей
            if 'summary_text' not in vn_data or not vn_data['summary_text']:
                logger.warning(f"  Пропуск {title}: отсутствует summary_text")
                error_count += 1
                continue
            
            # --- A. Генерация Вектора ---
            vector_str = generate_embedding(vn_data['summary_text'])
            
            # --- B. Вставка в vn_titles (Основная таблица) ---
            cursor.execute("""
                INSERT INTO vn_titles (title, original_title, rating, avg_playtime_h, cover_url, summary_text, embedding_vector, vndb_id)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s) 
                RETURNING id;
            """, (
                vn_data.get('title'),
                vn_data.get('original_title'),
                vn_data.get('rating'),  
                vn_data.get('avg_playtime_h'),
                vn_data.get('cover_url'),
                vn_data['summary_text'],
                vector_str,
                vn_data.get('vndb_id')
            ))
            result = cursor.fetchone()
            if not result:
                raise ValueError("Не удалось получить ID после вставки")
            vn_id = result[0]

            # --- C. Обработка Связей ---
            
            # 1. Producer/Издатель
            if 'producer' in vn_data and vn_data['producer']:
                producer_id = get_or_create_id(cursor, 'producers', 'name', vn_data['producer'])
                cursor.execute("INSERT INTO vn_producers (vn_id, producer_id) VALUES (%s, %s) ON CONFLICT (vn_id, producer_id) DO NOTHING;", (vn_id, producer_id))
            
            # 2. Tags/Теги
            for tag_name in vn_data.get('tags', []):
                if tag_name:  # Проверка на пустые теги
                    tag_id = get_or_create_id(cursor, 'tags', 'name', tag_name)
                    cursor.execute("INSERT INTO vn_tags (vn_id, tag_id) VALUES (%s, %s) ON CONFLICT (vn_id, tag_id) DO NOTHING;", (vn_id, tag_id))
            
            # 3. Screenshots/Кадры
            for order, url in enumerate(vn_data.get('screenshot_urls', [])):
                if url:  # Проверка на пустые URL
                    cursor.execute("""
                        INSERT INTO vn_screenshots (vn_id, image_url, sort_order)
                        VALUES (%s, %s, %s);
                    """, (vn_id, url, order + 1)) 
            
            conn.commit()
            success_count += 1
            logger.info(f"  -> Успешно загружена. ID: {vn_id}")
            
        except Exception as e:
            conn.rollback()
            error_count += 1
            logger.error(f"  !!! Критическая ошибка при загрузке {title}: {e}", exc_info=True)
            
    cursor.close()
    conn.close()
    logger.info(f"\nЗагрузка данных завершена. Успешно: {success_count}, Ошибок: {error_count}")

# --- 5. Запуск ---
if __name__ == "__main__":
    load_data('vn_data.json')
