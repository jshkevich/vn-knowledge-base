-- create_tables.sql
CREATE EXTENSION IF NOT EXISTS vector;

-- Таблица для разработчиков/издателей
CREATE TABLE IF NOT EXISTS producers (
    id SERIAL PRIMARY KEY,
    name VARCHAR(200) UNIQUE NOT NULL
);

-- Таблица для тегов
CREATE TABLE IF NOT EXISTS tags (
    id SERIAL PRIMARY KEY,
    name VARCHAR(100) UNIQUE NOT NULL
);

-- Основная таблица визуальных новелл
CREATE TABLE IF NOT EXISTS vn_titles (
    id SERIAL PRIMARY KEY,
    title VARCHAR(500) NOT NULL,
    original_title VARCHAR(500),
    summary_text TEXT NOT NULL,
    embedding_vector vector(768) NOT NULL,
    cover_url VARCHAR(2048),
    rating NUMERIC(3, 2),
    avg_playtime_h INTEGER,
    vndb_id VARCHAR(50) UNIQUE
);

-- Индекс для ускорения векторного поиска
CREATE INDEX IF NOT EXISTS hnsw_index ON vn_titles USING hnsw (embedding_vector vector_l2_ops);

-- Связующая таблица для новелл и разработчиков
CREATE TABLE IF NOT EXISTS vn_producers (
    vn_id INTEGER REFERENCES vn_titles(id) ON DELETE CASCADE,
    producer_id INTEGER REFERENCES producers(id) ON DELETE CASCADE,
    PRIMARY KEY (vn_id, producer_id)
);

-- Связующая таблица для новелл и тегов
CREATE TABLE IF NOT EXISTS vn_tags (
    vn_id INTEGER REFERENCES vn_titles(id) ON DELETE CASCADE,
    tag_id INTEGER REFERENCES tags(id) ON DELETE CASCADE,
    PRIMARY KEY (vn_id, tag_id)
);

-- Таблица для скриншотов
CREATE TABLE IF NOT EXISTS vn_screenshots (
    id SERIAL PRIMARY KEY,
    vn_id INTEGER REFERENCES vn_titles(id) ON DELETE CASCADE,
    image_url VARCHAR(2048) NOT NULL,
    sort_order INTEGER,
    UNIQUE (vn_id, image_url)
);

-- Таблица для отзывов
CREATE TABLE IF NOT EXISTS vn_reviews (
    id SERIAL PRIMARY KEY,
    vn_id INTEGER REFERENCES vn_titles(id) ON DELETE CASCADE,
    reviewer_id VARCHAR(100),
    score NUMERIC(3, 2),
    review_text TEXT NOT NULL,
    review_date DATE
);