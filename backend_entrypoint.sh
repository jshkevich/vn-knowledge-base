#!/bin/bash
set -e

# Устанавливаем настройки подключения для psql
export PGPASSWORD=$DB_PASSWORD 

# 1. Создание таблиц (всегда безопасно, так как используется IF NOT EXISTS)
echo "Running create_tables.sql..."
psql -h $DB_HOST -U $DB_USER -d $DB_NAME -f /app/create_tables.sql

# 2. Проверка, есть ли данные в таблице vn_titles
echo "Checking if data needs to be loaded..."
# Если SELECT count(*) вернет 0, то таблица пуста, и нужно загрузить данные
DATA_COUNT=$(psql -h $DB_HOST -U $DB_USER -d $DB_NAME -t -c "SELECT count(*) FROM vn_titles;")
DATA_COUNT=$(echo $DATA_COUNT | xargs) # Удаление пробелов

if [ "$DATA_COUNT" -eq 0 ]; then
  echo "Database is empty. Starting data_loader.py..."
  python data_loader.py
else
  echo "Data already exists ($DATA_COUNT rows). Skipping data_loader.py."
fi

# 3. Запуск основного приложения (FastAPI)
echo "Starting Uvicorn..."
exec uvicorn main:app --host 0.0.0.0 --port 8000