"""
Модуль для работы с VNDB
Получает рейтинг и время прохождения визуальных новелл
Поддерживает официальный API и парсинг HTML как fallback
"""
import requests
import re
import json
import logging
from typing import Dict, Optional
try:
    from bs4 import BeautifulSoup
except ImportError:
    BeautifulSoup = None
    logging.warning("BeautifulSoup4 не установлен. Установите: pip install beautifulsoup4")
from config import logger, VNDB_API_TOKEN, VNDB_USE_OFFICIAL_API

def extract_vndb_id(vndb_id_str: str) -> Optional[int]:
    """
    Извлекает числовой ID из строки VNDB ID.
    Примеры: "v17" -> 17, "v12345" -> 12345, "17" -> 17
    """
    if not vndb_id_str:
        return None
    
    vndb_id_str = vndb_id_str.strip().lower().lstrip('v')
    match = re.search(r'\d+', vndb_id_str)
    if match:
        return int(match.group())
    return None

def convert_length_to_hours(length_minutes: Optional[int]) -> Optional[int]:
    """Конвертирует время прохождения из минут в часы."""
    if length_minutes is None:
        return None
    return max(1, round(length_minutes / 60))

def fetch_vndb_data_official_api(vndb_id: int) -> Optional[Dict[str, any]]:
    """
    Получает данные через официальный VNDB API v2 (Kana).
    Требует токен авторизации.
    """
    if not VNDB_API_TOKEN:
        return None
    
    try:
        # VNDB API v2 использует JSON-RPC формат
        url = "https://api.vndb.org/kana/vn"
        
        headers = {
            'Content-Type': 'application/json',
            'Authorization': f'Token {VNDB_API_TOKEN}'
        }
        
        # Формируем запрос в формате VNDB API.
        # Берем рейтинг, примерную длительность, теги и стафф.
        # rating: целое 10–100, length_minutes: int
        # tags: список объектов с полями name, category, rating, spoiler
        # staff: список объектов с полями name, role, note
        payload = {
            "filters": ["id", "=", vndb_id],
            "fields": "rating,length_minutes,tags{name,category,rating,spoiler},staff{name,role,note}"
        }
        
        response = requests.post(url, json=payload, headers=headers, timeout=10)
        
        if response.status_code == 200:
            data = response.json()
            if 'results' in data and len(data['results']) > 0:
                vn_data = data['results'][0]

                # Рейтинг и длительность
                rating_raw = vn_data.get('rating')
                length_minutes = vn_data.get('length_minutes')

                rating: Optional[float] = None
                if rating_raw is not None:
                    # VNDB API возвращает рейтинг как 10–100
                    rating = float(rating_raw) / 10.0

                length_hours = convert_length_to_hours(length_minutes)

                # Теги (фильтруем 18+ / эротические теги по категории 'ero')
                tags = []
                for t in vn_data.get('tags') or []:
                    name = t.get('name')
                    if not name:
                        continue
                    category = t.get("category")
                    # Пропускаем эротические теги (18+)
                    if category == "ero":
                        continue
                    tags.append({
                        "name": name,
                        "category": category,
                        "rating": t.get("rating"),
                        "spoiler": t.get("spoiler"),
                    })

                # Стафф
                staff = []
                for s in vn_data.get('staff') or []:
                    name = s.get("name")
                    if not name:
                        continue
                    staff.append({
                        "name": name,
                        "role": s.get("role"),
                        "note": s.get("note"),
                    })

                result = {
                    "rating": rating,
                    "length_minutes": length_minutes,
                    "length_hours": length_hours,
                    "tags": tags,
                    "staff": staff,
                }
                logger.info(
                    f"Получены данные через официальный VNDB API: "
                    f"rating={rating}, length={length_hours}ч, tags={len(tags)}, staff={len(staff)}"
                )
                return result
        
        return None
    except Exception as e:
        logger.error(f"Ошибка при запросе к официальному VNDB API: {e}")
        return None

def parse_rating_from_html(html: str) -> Optional[float]:
    """Парсит рейтинг из HTML страницы VNDB."""
    try:
        if BeautifulSoup is None:
            return None
        
        soup = BeautifulSoup(html, 'html.parser')
        
        # Метод 1: Ищем рейтинг в таблице статистики
        # VNDB показывает рейтинг в формате "X.XX" в таблице
        stats_sections = soup.find_all(['div', 'table', 'section'], 
                                      class_=re.compile(r'stats|rating|info|details', re.IGNORECASE))
        
        for section in stats_sections:
            text = section.get_text()
            # Ищем паттерн типа "Rating: 8.45" или "8.45 / 10" или просто "8.45"
            # VNDB обычно показывает рейтинг рядом со словом "rating" или "score"
            patterns = [
                r'(?:rating|score)[:\s]+([\d.]+)',
                r'([\d.]+)\s*(?:/|out of)\s*10',
                r'([\d.]+)\s*rating',
            ]
            for pattern in patterns:
                match = re.search(pattern, text, re.IGNORECASE)
                if match:
                    rating = float(match.group(1))
                    if 0 <= rating <= 10:
                        return rating
        
        # Метод 2: Ищем элементы с числовым рейтингом
        # VNDB может использовать классы типа "rating-value" или подобные
        rating_elements = soup.find_all(['span', 'div', 'td', 'strong'], 
                                       class_=re.compile(r'rating|score', re.IGNORECASE))
        for elem in rating_elements:
            text = elem.get_text().strip()
            # Ищем число в формате X.XX
            match = re.search(r'^([\d.]+)$', text)
            if match:
                rating = float(match.group(1))
                if 0 <= rating <= 10:
                    return rating
        
        # Метод 3: Ищем в JSON-LD или встроенных данных
        scripts = soup.find_all('script')
        for script in scripts:
            if script.string:
                # Ищем JSON данные
                json_match = re.search(r'\{[^}]*"rating"[^}]*\}', script.string, re.IGNORECASE)
                if json_match:
                    try:
                        data = json.loads(json_match.group(0))
                        if 'rating' in data:
                            rating = float(data['rating'])
                            if rating > 10:
                                rating = rating / 10
                            if 0 <= rating <= 10:
                                return rating
                    except:
                        pass
        
        # Метод 4: Ищем в raw HTML тексте более агрессивно
        # VNDB может хранить рейтинг в data-атрибутах или в скрытых элементах
        rating_patterns = [
            r'data-rating=["\']?([\d.]+)',
            r'rating["\']?\s*[:=]\s*["\']?([\d.]+)',
            r'"rating":\s*([\d.]+)',
            r'ratingValue["\']?\s*[:=]\s*["\']?([\d.]+)',
        ]
        
        for pattern in rating_patterns:
            matches = re.finditer(pattern, html, re.IGNORECASE)
            for match in matches:
                try:
                    rating = float(match.group(1))
                    if 0 <= rating <= 10:
                        return rating
                    elif 10 < rating <= 100:
                        return rating / 10
                except ValueError:
                    continue
        
        # Метод 5: Ищем в тексте страницы числа, которые могут быть рейтингом
        # VNDB обычно показывает рейтинг в диапазоне 6-10
        body_text = soup.get_text()
        # Ищем числа в формате X.XX рядом со словами rating, score, average
        rating_context = re.search(
            r'(?:rating|score|average)[^0-9]*([6-9]\.[\d]{2}|10\.00)', 
            body_text, re.IGNORECASE
        )
        if rating_context:
            try:
                rating = float(rating_context.group(1))
                if 0 <= rating <= 10:
                    return rating
            except ValueError:
                pass
        
        # Метод 6: Ищем рейтинг в таблице с классом "vnstats" или подобном (специфично для VNDB)
        vnstats = soup.find_all(['div', 'table'], class_=re.compile(r'vnstats|vnstatsbox', re.IGNORECASE))
        for stats in vnstats:
            # Ищем строку с рейтингом
            rows = stats.find_all(['tr', 'div'])
            for row in rows:
                text = row.get_text()
                if re.search(r'rating|score', text, re.IGNORECASE):
                    # Ищем число в этой строке
                    numbers = re.findall(r'([\d.]+)', text)
                    for num_str in numbers:
                        try:
                            num = float(num_str)
                            if 0 <= num <= 10:
                                return num
                            elif 10 < num <= 100:
                                return num / 10
                        except ValueError:
                            continue
        
        # Метод 7: Ищем в data-атрибутах элементов
        elements_with_data = soup.find_all(attrs={'data-rating': True})
        for elem in elements_with_data:
            try:
                rating = float(elem['data-rating'])
                if 0 <= rating <= 10:
                    return rating
                elif rating > 10:
                    return rating / 10
            except (ValueError, KeyError):
                continue
        
        return None
    except Exception as e:
        logger.debug(f"Ошибка при парсинге рейтинга: {e}")
        return None

def parse_length_from_html(html: str) -> Optional[int]:
    """Парсит время прохождения из HTML страницы VNDB. Возвращает время в минутах."""
    try:
        if BeautifulSoup is None:
            return None
        
        soup = BeautifulSoup(html, 'html.parser')
        
        # Метод 1: Ищем в таблице статистики
        stats_sections = soup.find_all(['div', 'table', 'section'], 
                                      class_=re.compile(r'stats|length|info|details', re.IGNORECASE))
        
        for section in stats_sections:
            text = section.get_text()
            # Паттерн для "Length: X hours Y minutes" или "Xh" или "X minutes"
            match = re.search(
                r'length[:\s]+(?:(\d+)\s*(?:hours?|h))?\s*(?:and|\+)?\s*(?:(\d+)\s*(?:minutes?|min|m))?', 
                text, re.IGNORECASE
            )
            if match:
                hours = int(match.group(1)) if match.group(1) else 0
                minutes = int(match.group(2)) if match.group(2) else 0
                if hours > 0 or minutes > 0:
                    return hours * 60 + minutes
        
        # Метод 2: Ищем элементы с классом length
        length_elements = soup.find_all(['span', 'div', 'td'], 
                                       class_=re.compile(r'length', re.IGNORECASE))
        for elem in length_elements:
            text = elem.get_text()
            match = re.search(r'(\d+)\s*(?:hours?|h|minutes?|min|m)', text, re.IGNORECASE)
            if match:
                num = int(match.group(1))
                unit = match.group(0).lower()
                if 'hour' in unit or ('h' in unit and 'min' not in unit):
                    return num * 60
                else:
                    return num
        
        # Метод 3: Ищем в JSON-LD
        json_ld = soup.find('script', type='application/ld+json')
        if json_ld and json_ld.string:
            try:
                data = json.loads(json_ld.string)
                if isinstance(data, dict):
                    for key in ['duration', 'timeRequired', 'length']:
                        if key in data:
                            duration = data[key]
                            if isinstance(duration, str):
                                # Парсим ISO 8601 формат "PT2H30M" или "2 hours"
                                h_match = re.search(r'(\d+)H', duration, re.IGNORECASE)
                                m_match = re.search(r'(\d+)M', duration, re.IGNORECASE)
                                hours = int(h_match.group(1)) if h_match else 0
                                minutes = int(m_match.group(1)) if m_match else 0
                                if hours > 0 or minutes > 0:
                                    return hours * 60 + minutes
            except (json.JSONDecodeError, (KeyError, ValueError, TypeError)):
                pass
        
        # Метод 4: Ищем паттерны в HTML
        length_patterns = [
            r'length[:\s]+(?:(\d+)\s*(?:hours?|h))?\s*(?:and|\+)?\s*(?:(\d+)\s*(?:minutes?|min|m))?',
            r'(\d+)\s*(?:hours?|h)\s*(?:and|\+)?\s*(?:(\d+)\s*(?:minutes?|min|m))?',
        ]
        
        for pattern in length_patterns:
            match = re.search(pattern, html, re.IGNORECASE)
            if match:
                if len(match.groups()) == 2 and match.group(1) and match.group(2):
                    hours = int(match.group(1))
                    minutes = int(match.group(2))
                    return hours * 60 + minutes
                elif match.group(1):
                    num = int(match.group(1))
                    full_match = match.group(0).lower()
                    if 'hour' in full_match or ('h' in full_match and 'min' not in full_match):
                        return num * 60
                    else:
                        return num
        
        return None
    except Exception as e:
        logger.debug(f"Ошибка при парсинге времени прохождения: {e}")
        return None

def fetch_vndb_data(vndb_id_str: str) -> Optional[Dict[str, any]]:
    """
    Получает данные о визуальной новелле с VNDB.
    Сначала пытается использовать официальный API, затем парсинг HTML.
    
    Args:
        vndb_id_str: VNDB ID в формате "v17" или "17"
    
    Returns:
        Словарь с данными: {'rating': float, 'length_minutes': int, 'length_hours': int}
        или None в случае ошибки
    """
    vndb_id = extract_vndb_id(vndb_id_str)
    if not vndb_id:
        logger.warning(f"Некорректный VNDB ID: {vndb_id_str}")
        return None
    
    # Пробуем официальный API, если доступен
    if VNDB_USE_OFFICIAL_API and VNDB_API_TOKEN:
        logger.info(f"Использование официального VNDB API для ID: {vndb_id}")
        result = fetch_vndb_data_official_api(vndb_id)
        if result:
            return result
        logger.warning("Официальный API не вернул данные, используем парсинг HTML")
    
    # Fallback: парсинг HTML
    try:
        url = f"https://vndb.org/v{vndb_id}"
        headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36',
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8',
            'Accept-Language': 'en-US,en;q=0.5',
        }
        
        logger.info(f"Запрос к VNDB для ID: {vndb_id} (парсинг HTML)")
        response = requests.get(url, headers=headers, timeout=15)
        
        if response.status_code == 404:
            logger.warning(f"VNDB ID {vndb_id} не найден (404)")
            return None
        
        if response.status_code != 200:
            logger.warning(f"VNDB вернул статус {response.status_code}")
            return None
        
        html = response.text
        
        # Проверяем, что страница существует
        if f'v{vndb_id}' not in html and f'/v{vndb_id}' not in html:
            logger.warning(f"Страница VNDB для ID {vndb_id} не найдена")
            return None
        
        # Парсим данные
        rating = parse_rating_from_html(html)
        length_minutes = parse_length_from_html(html)
        length_hours = convert_length_to_hours(length_minutes)
        
        if rating is None and length_hours is None:
            logger.warning(f"Не удалось извлечь данные с VNDB для ID {vndb_id}")
            return None
        
        result = {
            'rating': rating,
            'length_minutes': length_minutes,
            'length_hours': length_hours
        }
        
        logger.info(f"Получены данные с VNDB: rating={rating}, length={length_hours}ч")
        return result
        
    except requests.exceptions.RequestException as e:
        logger.error(f"Ошибка при запросе к VNDB: {e}")
        return None
    except Exception as e:
        logger.error(f"Неожиданная ошибка при получении данных с VNDB: {e}", exc_info=True)
        return None
