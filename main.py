from fastapi import FastAPI, HTTPException, Response
from pydantic import BaseModel, Field, field_validator
from starlette.middleware.cors import CORSMiddleware
import psycopg2
from psycopg2 import pool
from sentence_transformers import SentenceTransformer
import sys
import logging
import re
from typing import List, Dict, Any, Optional
from contextlib import contextmanager
from urllib.parse import urlparse
from datetime import date

# Импорт конфигурации
from config import (
    DB_CONFIG,
    MODEL_NAME,
    logger,
    MAX_QUERY_LENGTH,
    MAX_TITLE_LENGTH,
    MAX_SUMMARY_LENGTH,
    MAX_TAG_LENGTH,
    MAX_URL_LENGTH,
    MIN_LIMIT,
    MAX_LIMIT,
    DB_POOL_MIN_CONN,
    DB_POOL_MAX_CONN,
    VNDB_AUTO_UPDATE,
)

# Импорт VNDB API
from vndb_api import fetch_vndb_data

# --- 1. Инициализация FastAPI ---
app = FastAPI(
    title="База Знаний Визуальных Новелл (Семантический Поиск)",
    description="API с гибридным поиском (Semantic + SQL Filters) и интеграцией VNDB."
)

# --- Настройка CORS ---
origins = ["http://localhost:3000", "http://127.0.0.1:3000", "http://localhost:8501", "http://127.0.0.1:8501"]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins, allow_credentials=True, allow_methods=["*"], allow_headers=["*"],
)

# --- 2. Глобальные переменные ---
model = None
db_pool = None

# --- 3. Хелперы БД ---

@contextmanager
def get_db_cursor():
    """Контекстный менеджер для получения курсора из пула соединений."""
    conn = None
    cursor = None
    try:
        conn = db_pool.getconn()
        cursor = conn.cursor()
        yield cursor
        conn.commit()
    except Exception as e:
        if conn:
            conn.rollback()
        logger.error(f"Ошибка БД: {e}", exc_info=True)
        raise
    finally:
        if cursor:
            cursor.close()
        if conn:
            db_pool.putconn(conn)

def _get_or_create_id(cursor, table_name: str, column_name: str, value: str) -> int:
    """Получает или создает ID для справочных таблиц (producers, tags)."""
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

def validate_url(url: Optional[str]) -> Optional[str]:
    """Валидация URL."""
    if url is None or url == "":
        return None
    if len(url) > MAX_URL_LENGTH:
        raise ValueError(f"URL слишком длинный (максимум {MAX_URL_LENGTH} символов)")
    try:
        result = urlparse(url)
        if not all([result.scheme, result.netloc]):
            raise ValueError("Некорректный формат URL")
        return url
    except Exception as e:
        raise ValueError(f"Некорректный URL: {e}")


# --- 4. Логика Гибридного Поиска (Parsing) ---

def parse_query_filters(query: str) -> dict:
    """
    Извлекает фильтры (рейтинг, время) из естественного языка.
    Возвращает словарь фильтров и очищенный текст для векторизации.
    """
    filters = {
        "min_rating": None,
        "max_playtime": None,
        "min_playtime": None
    }
    
    clean_query = query

    # 1. Парсинг рейтинга (пример: "рейтинг выше 8", "оценка > 7.5", "rating 8+")
    # Паттерны: rating/score/оценка [words] number
    rating_pattern = re.search(r'(?:rating|score|рейтинг|оценка)\s*(?:>|above|выше|больше|от)?\s*(\d+(?:\.\d+)?)', clean_query, re.IGNORECASE)
    if rating_pattern:
        try:
            val = float(rating_pattern.group(1))
            if 0 <= val <= 10:
                filters["min_rating"] = val
                # Удаляем подстроку из запроса
                clean_query = re.sub(r'(?:rating|score|рейтинг|оценка)\s*(?:>|above|выше|больше|от)?\s*(\d+(?:\.\d+)?)', '', clean_query, flags=re.IGNORECASE)
        except ValueError:
            pass

    # 2. Парсинг времени "Меньше X часов" (пример: "меньше 10 часов", "shorter than 5h")
    time_less_pattern = re.search(r'(?:<|less than|shorter than|меньше|до|под)\s*(\d+)\s*(?:h|hours|часов|часа)', clean_query, re.IGNORECASE)
    if time_less_pattern:
        try:
            filters["max_playtime"] = int(time_less_pattern.group(1))
            clean_query = re.sub(r'(?:<|less than|shorter than|меньше|до|под)\s*(\d+)\s*(?:h|hours|часов|часа)', '', clean_query, flags=re.IGNORECASE)
        except ValueError:
            pass
            
    # 3. Парсинг времени "Больше X часов" (пример: "больше 20 часов", "over 30h")
    time_more_pattern = re.search(r'(?:>|more than|longer than|больше|более|от)\s*(\d+)\s*(?:h|hours|часов|часа)', clean_query, re.IGNORECASE)
    if time_more_pattern:
        try:
            filters["min_playtime"] = int(time_more_pattern.group(1))
            clean_query = re.sub(r'(?:>|more than|longer than|больше|более|от)\s*(\d+)\s*(?:h|hours|часов|часа)', '', clean_query, flags=re.IGNORECASE)
        except ValueError:
            pass

    # Очистка от лишних пробелов и знаков препинания, оставшихся после удаления
    clean_query = re.sub(r'\s+', ' ', clean_query).strip()
    
    return {"filters": filters, "clean_query": clean_query}

def generate_query_embedding(text: str) -> str:
    """Генерирует вектор из текста и форматирует его для SQL."""
    if model is None:
        raise RuntimeError("LLM-модель не загружена.")
    
    # Если текст пустой (например, запрос был только "рейтинг > 8"), 
    # используем нейтральное слово для вектора, чтобы SQL не сломался,
    # хотя основной фильтр будет по рейтингу.
    if not text.strip():
        text = "visual novel story" 
        
    embedding = model.encode(text, convert_to_tensor=False)
    return '[' + ','.join(map(str, embedding)) + ']'


# --- 5. МОДЕЛИ PYDANTIC (Schemas) ---

class SearchResult(BaseModel):
    id: int
    title: str
    summary_text: str
    cover_url: str | None = None
    rating: float | None = None
    similarity_score: float
    producer_name: str | None = None

class SearchRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=MAX_QUERY_LENGTH)
    limit: int = Field(default=10, ge=MIN_LIMIT, le=MAX_LIMIT)
    min_rating: float | None = Field(None, ge=0, le=10)
    max_playtime_hours: int | None = Field(None, ge=1)

class ScreenshotDetail(BaseModel):
    image_url: str = Field(..., max_length=MAX_URL_LENGTH)
    vn_id: int | None = None

class TagDetail(BaseModel):
    name: str

class StaffDetail(BaseModel):
    name: str
    role: str | None = None
    role_detail: str | None = None

class ReviewDetail(BaseModel):
    reviewer_id: str | None = None
    score: float | None = None
    review_text: str
    review_date: date | None = None

class VndbDetail(BaseModel):
    id: int
    title: str
    original_title: str | None = None
    summary_text: str
    cover_url: str | None = None
    rating: float | None = None
    avg_playtime_h: int | None = None
    tags: List[TagDetail]
    screenshots: List[ScreenshotDetail]
    producer_name: str | None = None
    staff: List[StaffDetail] = []
    reviews: List[ReviewDetail] = []

class VnCreateRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=MAX_TITLE_LENGTH)
    original_title: str | None = Field(None, max_length=MAX_TITLE_LENGTH)
    summary_text: str = Field(..., min_length=1, max_length=MAX_SUMMARY_LENGTH)
    producer_name: str = Field(..., min_length=1, max_length=200)
    tags: List[str] = Field(..., min_items=0)
    vndb_id: str | None = Field(None, max_length=50)
    rating: float | None = Field(None, ge=0.0, le=10.0)
    avg_playtime_h: int | None = Field(None, ge=1)
    cover_url: str | None = None
    
    @field_validator('cover_url')
    @classmethod
    def validate_cover_url(cls, v: str | None) -> str | None:
        return validate_url(v)

class VnUpdateRequest(BaseModel):
    title: str | None = None
    original_title: str | None = None
    summary_text: str | None = None
    producer_name: str | None = None
    tags: List[str] | None = None
    vndb_id: str | None = None
    rating: float | None = None
    avg_playtime_h: int | None = None
    cover_url: str | None = None


# --- 6. Start/Stop Events ---

@app.on_event("startup")
def startup_event():
    global model, db_pool
    try:
        logger.info(f"Загрузка LLM: {MODEL_NAME}...")
        model = SentenceTransformer(MODEL_NAME, device='cpu') 
        logger.info("LLM успешно загружена.")
    except Exception as e:
        logger.critical(f"Ошибка загрузки модели: {e}", exc_info=True)
        sys.exit(1)
    
    try:
        logger.info("Создание пула соединений БД...")
        db_pool = psycopg2.pool.ThreadedConnectionPool(
            DB_POOL_MIN_CONN, DB_POOL_MAX_CONN, **DB_CONFIG
        )
        logger.info("Пул соединений создан.")
    except Exception as e:
        logger.critical(f"Ошибка БД: {e}", exc_info=True)
        sys.exit(1)

@app.on_event("shutdown")
def shutdown_event():
    global db_pool
    if db_pool:
        db_pool.closeall()
        logger.info("Пул соединений закрыт.")


# =========================================================================
# 7. ЭНДПОИНТЫ API
# =========================================================================

# --- 7.1 Поиск (ГИБРИДНЫЙ) ---
@app.post("/search_semantic", response_model=List[SearchResult])
def search_visual_novel(request: SearchRequest):
    """
    Поиск с явными фильтрами из UI.
    """
    raw_query = request.query
    limit = request.limit
    
    # Векторизуем текст запроса (сам сюжет/тему)
    try:
        query_vector_str = generate_query_embedding(raw_query)
    except Exception as e:
        logger.error(f"Vectorization error: {e}")
        raise HTTPException(status_code=500, detail="Error generating embedding")

    # Формируем SQL запрос
    where_clauses = ["1=1"]
    params = [query_vector_str] # Параметр для оператора <=>

    # Применяем фильтры, если они переданы
    if request.min_rating is not None:
        where_clauses.append("vt.rating >= %s")
        params.append(request.min_rating)
    
    if request.max_playtime_hours is not None:
        # Ищем игры, которые короче или равны указанному времени
        # (Или равны, если хотите точное совпадение, но обычно ищут "не более X часов")
        where_clauses.append("vt.avg_playtime_h <= %s")
        params.append(request.max_playtime_hours)

    # Добавляем лимит
    params.append(limit)
    
    where_str = " AND ".join(where_clauses)

    SQL_QUERY = f"""
    SELECT 
        vt.id, vt.title, vt.summary_text, vt.cover_url, vt.rating,
        1 - (vt.embedding_vector <=> %s) AS similarity_score,
        (SELECT p.name FROM producers p 
         JOIN vn_producers vp ON vp.producer_id = p.id 
         WHERE vp.vn_id = vt.id 
         LIMIT 1) AS producer_name
    FROM vn_titles vt
    WHERE {where_str}
    ORDER BY similarity_score DESC
    LIMIT %s;
    """
    
    results = []
    try:
        with get_db_cursor() as cursor:
            cursor.execute(SQL_QUERY, tuple(params))
            rows = cursor.fetchall()
            
            for row in rows:
                results.append(SearchResult(
                    id=row[0], 
                    title=row[1], 
                    summary_text=row[2], 
                    cover_url=row[3],
                    rating=float(row[4]) if row[4] is not None else None, 
                    similarity_score=float(row[5]),
                    producer_name=row[6]
                ))
    except Exception as e:
        logger.error(f"SQL Error: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Database search failed")
            
    return results

# --- 7.2 Случайные скриншоты (для главной страницы) ---
@app.get("/random_screenshots", response_model=List[ScreenshotDetail])
def get_random_screenshots():
    """Возвращает 5 случайных скриншотов из базы."""
    try:
        with get_db_cursor() as cursor:
            cursor.execute("""
                SELECT image_url, vn_id FROM vn_screenshots 
                ORDER BY RANDOM() 
                LIMIT 5;
            """)
            rows = cursor.fetchall()
            return [ScreenshotDetail(image_url=row[0], vn_id=row[1]) for row in rows]
    except Exception as e:
        logger.error(f"Random shots error: {e}")
        return []

# --- 7.3 Детальная информация (READ) ---
@app.get("/vn/{vn_id}", response_model=VndbDetail)
def get_visual_novel_detail(vn_id: int, response: Response):
    response.headers["Cache-Control"] = "no-cache, no-store"
    
    try:
        with get_db_cursor() as cursor:
            # Info
            cursor.execute("SELECT id, title, original_title, summary_text, cover_url, rating, avg_playtime_h, vndb_id FROM vn_titles WHERE id = %s;", (vn_id,))
            vn_data = cursor.fetchone()
            if not vn_data:
                raise HTTPException(status_code=404, detail="VN not found")

            # Screenshots
            cursor.execute("SELECT image_url FROM vn_screenshots WHERE vn_id = %s ORDER BY sort_order;", (vn_id,))
            screenshots = [ScreenshotDetail(image_url=r[0]) for r in cursor.fetchall()]
            
            # Producer
            cursor.execute("SELECT p.name FROM producers p JOIN vn_producers vp ON vp.producer_id = p.id WHERE vp.vn_id = %s LIMIT 1;", (vn_id,))
            prod_row = cursor.fetchone()
            producer_name = prod_row[0] if prod_row else None

            # Reviews
            cursor.execute("SELECT reviewer_id, score, review_text, review_date FROM vn_reviews WHERE vn_id = %s LIMIT 3;", (vn_id,))
            reviews = [ReviewDetail(reviewer_id=r[0], score=r[1], review_text=r[2], review_date=r[3]) for r in cursor.fetchall()]

            # Data prep
            rating_db = float(vn_data[5]) if vn_data[5] else None
            playtime_db = vn_data[6]
            vndb_id = vn_data[7]
            
            # API fetching (Tags, Staff, updated rating)
            api_rating, api_playtime = None, None
            api_tags, api_staff = [], []

            if vndb_id:
                vndb_res = fetch_vndb_data(vndb_id)
                if vndb_res:
                    api_rating = vndb_res.get("rating")
                    api_playtime = vndb_res.get("length_hours")
                    api_tags = vndb_res.get("tags", [])
                    api_staff = vndb_res.get("staff", [])

                    # Auto-update DB if enabled
                    if VNDB_AUTO_UPDATE and (api_rating or api_playtime):
                         # Simple logic: update if different
                        cursor.execute("UPDATE vn_titles SET rating = COALESCE(%s, rating), avg_playtime_h = COALESCE(%s, avg_playtime_h) WHERE id = %s", (api_rating, api_playtime, vn_id))

            # Final merge
            final_rating = api_rating if api_rating is not None else rating_db
            final_playtime = api_playtime if api_playtime is not None else playtime_db
            
            tags_list = [TagDetail(name=t["name"]) for t in api_tags if t.get("name")]
            staff_list = [StaffDetail(name=s["name"], role=s.get("role"), role_detail=s.get("note")) for s in api_staff if s.get("name")]

            return VndbDetail(
                id=vn_data[0],
                title=vn_data[1],
                original_title=vn_data[2],
                summary_text=vn_data[3],
                cover_url=vn_data[4],
                rating=final_rating,
                avg_playtime_h=final_playtime,
                tags=tags_list,
                screenshots=screenshots,
                producer_name=producer_name,
                staff=staff_list,
                reviews=reviews
            )
            
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Detail error: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Server error")

# --- 7.4 Создание (CREATE) ---
@app.post("/vn/create", response_model=SearchResult)
def create_visual_novel(request: VnCreateRequest):
    try:
        # VNDB Fetch logic for initial data
        rating, playtime = request.rating, request.avg_playtime_h
        if request.vndb_id:
            data = fetch_vndb_data(request.vndb_id)
            if data:
                rating = data.get('rating') or rating
                playtime = data.get('length_hours') or playtime
        
        vector_str = generate_query_embedding(request.summary_text)
        
        with get_db_cursor() as cursor:
            # Producer
            prod_id = _get_or_create_id(cursor, 'producers', 'name', request.producer_name)
            
            # Title insert
            cursor.execute("""
                INSERT INTO vn_titles (title, original_title, summary_text, embedding_vector, rating, avg_playtime_h, cover_url, vndb_id)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s) 
                RETURNING id;
            """, (request.title, request.original_title, request.summary_text, vector_str, rating, playtime, request.cover_url, request.vndb_id))
            vn_id = cursor.fetchone()[0]

            # Relations
            cursor.execute("INSERT INTO vn_producers (vn_id, producer_id) VALUES (%s, %s)", (vn_id, prod_id))
            for tag in request.tags:
                tag_id = _get_or_create_id(cursor, 'tags', 'name', tag)
                cursor.execute("INSERT INTO vn_tags (vn_id, tag_id) VALUES (%s, %s) ON CONFLICT DO NOTHING", (vn_id, tag_id))

            return SearchResult(
                id=vn_id, title=request.title, summary_text=request.summary_text,
                cover_url=request.cover_url, rating=rating, similarity_score=1.0, producer_name=request.producer_name
            )

    except Exception as e:
        logger.error(f"Create error: {e}")
        raise HTTPException(status_code=500, detail="Create failed")

# --- 7.5 Обновление (UPDATE) ---
@app.put("/vn/{vn_id}", response_model=VndbDetail)
def update_visual_novel(vn_id: int, request: VnUpdateRequest):
    try:
        with get_db_cursor() as cursor:
            # Fields logic
            fields, values = [], []
            if request.summary_text:
                vec = generate_query_embedding(request.summary_text)
                fields.extend(["summary_text = %s", "embedding_vector = %s"])
                values.extend([request.summary_text, vec])
            
            simple_map = {
                "title": request.title, "original_title": request.original_title,
                "vndb_id": request.vndb_id, "cover_url": request.cover_url,
                "rating": request.rating, "avg_playtime_h": request.avg_playtime_h
            }
            
            for col, val in simple_map.items():
                if val is not None:
                    fields.append(f"{col} = %s")
                    values.append(val)
            
            if fields:
                sql = f"UPDATE vn_titles SET {', '.join(fields)} WHERE id = %s"
                cursor.execute(sql, values + [vn_id])
            
            # Relations update (simple rewrite)
            if request.tags is not None:
                cursor.execute("DELETE FROM vn_tags WHERE vn_id = %s", (vn_id,))
                for t in request.tags:
                    tid = _get_or_create_id(cursor, 'tags', 'name', t)
                    cursor.execute("INSERT INTO vn_tags (vn_id, tag_id) VALUES (%s, %s) ON CONFLICT DO NOTHING", (vn_id, tid))
            
            if request.producer_name:
                pid = _get_or_create_id(cursor, 'producers', 'name', request.producer_name)
                cursor.execute("DELETE FROM vn_producers WHERE vn_id = %s", (vn_id,))
                cursor.execute("INSERT INTO vn_producers (vn_id, producer_id) VALUES (%s, %s)", (vn_id, pid))
        
        # Return updated object via GET logic
        temp_resp = Response()
        return get_visual_novel_detail(vn_id, temp_resp)

    except Exception as e:
        logger.error(f"Update error: {e}")
        raise HTTPException(status_code=500, detail="Update failed")

# --- 7.6 Root ---
@app.get("/")
def read_root():
    return {"message": "VN Semantic Search API is running."}