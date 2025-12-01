import streamlit as st
import requests
from typing import List, Dict, Any, Optional

# --- 1. Настройки API ---
# Используем имя сервиса 'backend' для работы внутри Docker Compose
API_BASE_URL = "http://backend:8000" 
SEARCH_URL = f"{API_BASE_URL}/search_semantic"
DETAIL_URL_TEMPLATE = f"{API_BASE_URL}/vn/"
CREATE_URL = f"{API_BASE_URL}/vn/create"
UPDATE_URL_TEMPLATE = f"{API_BASE_URL}/vn/"
RANDOM_SHOTS_URL = f"{API_BASE_URL}/random_screenshots"

# --- 2. CSS Стили ---
def inject_custom_css():
    st.markdown("""
        <style>
        #MainMenu {visibility: hidden;}
        footer {visibility: hidden;}
        
        .centered-title {
            text-align: center;
            font-size: 3rem;
            font-weight: 700;
            margin-bottom: 20px;
            color: #FF4B4B;
        }
        
        [data-testid="stMetricValue"] {
            font-size: 1.5rem;
        }
        
        .tag-chip {
            background-color: #333; 
            padding: 5px 10px; 
            border-radius: 15px; 
            margin: 3px; 
            display: inline-block; 
            font-size: 0.8em;
            border: 1px solid #555;
        }
        
        .streamlit-expanderHeader {
            font-weight: bold;
            color: #ccc;
        }
        </style>
    """, unsafe_allow_html=True)

# --- 3. Функции API ---

def get_random_screenshots():
    """Получает случайные скриншоты для главной страницы."""
    try:
        resp = requests.get(RANDOM_SHOTS_URL, timeout=2)
        return resp.json() if resp.status_code == 200 else []
    except Exception as e:
        # st.warning(f"Ошибка подключения к API для случайных кадров: {e}")
        return []

def call_search_api(query: str, limit: int, min_rating: float = 0, max_playtime: int = 0) -> List[Dict[str, Any]] | None:
    payload = {
        "query": query, 
        "limit": limit
    }
    if min_rating > 0:
        payload["min_rating"] = min_rating
    if max_playtime > 0:
        payload["max_playtime_hours"] = max_playtime

    try:
        response = requests.post(SEARCH_URL, json=payload)
        response.raise_for_status()
        return response.json()
    except Exception as e:
        st.error(f"Ошибка поиска: {e}")
        return None

def fetch_vn_detail(vn_id: int) -> Dict[str, Any] | None:
    try:
        response = requests.get(f"{DETAIL_URL_TEMPLATE}{vn_id}")
        response.raise_for_status()
        return response.json()
    except Exception as e:
        st.error(f"Ошибка загрузки деталей: {e}")
        return None

def create_vn_api(data: Dict[str, Any]) -> bool:
    try:
        response = requests.post(CREATE_URL, json=data)
        response.raise_for_status()
        return True
    except Exception as e:
        st.error(f"Ошибка создания: {e}")
        return False

def update_vn_api(vn_id: int, data: Dict[str, Any]) -> bool:
    try:
        response = requests.put(f"{UPDATE_URL_TEMPLATE}{vn_id}", json=data)
        response.raise_for_status()
        return True
    except Exception as e:
        st.error(f"Ошибка обновления: {e}")
        return False

# --- 4. Функции управления состоянием ---

def clear_main_state():
    """Очищает состояние, связанное с поиском и главной страницей."""
    if 'last_results' in st.session_state:
        del st.session_state.last_results
    if 'random_shots_cache' in st.session_state:
        # Очистка кэша случайных картинок, чтобы при следующем заходе получить новый набор
        del st.session_state.random_shots_cache

# --- 5. Страницы Интерфейса ---

def display_detail_page(vn: Dict[str, Any]):
    col_nav_back, _, col_nav_edit = st.columns([1, 10, 1])
    with col_nav_back:
        if st.button("⬅️", key="back_btn", help="Вернуться к поиску"):
            clear_main_state()
            st.session_state.page = 'search'
            st.rerun()
    with col_nav_edit:
        if st.button("✏️", key="edit_btn", help="Редактировать"):
            st.session_state.page = 'admin'
            st.session_state.edit_vn_id = vn['id']
            st.rerun()

    st.markdown(f"<h1 style='text-align: center; margin-top: -20px;'>{vn['title']}</h1>", unsafe_allow_html=True)
    if vn['original_title']:
        st.markdown(f"<h4 style='text-align: center; color: gray;'>{vn['original_title']}</h4>", unsafe_allow_html=True)
    
    st.markdown("---")
    m1, m2, m3, m4 = st.columns(4)
    
    with m1:
        val = f"{vn['rating']:.2f}" if vn['rating'] else "N/A"
        st.metric("⭐ Рейтинг", val)
    
    with m2:
        val = f"{vn['avg_playtime_h']} ч." if vn['avg_playtime_h'] else "N/A"
        st.metric("⏱️ Время", val)
        
    with m3:
        st.markdown("**Разработчик**")
        st.caption(vn['producer_name'] if vn.get('producer_name') else "Не указан")
        
    with m4:
        st.markdown("**ID**")
        st.caption(f"#{vn['id']}")

    st.markdown("---")
    
    col_left, col_right = st.columns([1, 2])
    
    with col_left:
        if vn['cover_url']:
            st.image(vn['cover_url'], width='stretch')
        else:
            st.info("Нет обложки")

    with col_right:
        if vn['screenshots']:
            st.subheader("📸 Кадры")
            cols = st.columns(3)
            for i, shot in enumerate(vn['screenshots'][:6]): 
                with cols[i % 3]:
                    st.image(shot['image_url'], width='stretch')
        
        st.subheader("📖 Описание")
        st.write(vn['summary_text'])

    st.markdown("---")
    
    c_tags, c_staff = st.columns(2)
    with c_tags:
        st.subheader("🏷️ Теги")
        if vn['tags']:
            html_tags = "".join([f"<span class='tag-chip'>{t['name']}</span>" for t in vn['tags']])
            st.markdown(html_tags, unsafe_allow_html=True)
        else:
            st.caption("Нет тегов")
            
    with c_staff:
        st.subheader("👥 Команда")
        if vn['staff']:
            for s in vn['staff'][:5]:
                st.text(f"{s['name']} — {s.get('role', 'Участник')}")
        else:
            st.caption("Нет данных о команде")

def main_search_page():
    # --- ЛОГИКА КЭШИРОВАНИЯ СЛУЧАЙНЫХ КАДРОВ ---
    # Фиксируем список кадров при первом запуске страницы
    if 'random_shots_cache' not in st.session_state:
        st.session_state.random_shots_cache = get_random_screenshots()
    
    _, center_col, _ = st.columns([1, 8, 1])
    
    with center_col:
        st.markdown("<div class='centered-title'>VN Search</div>", unsafe_allow_html=True)
        
        with st.form(key='search_form'):
            query_text = st.text_input("Поиск", placeholder="Например: магия, детектив...", label_visibility="collapsed")
            
            with st.expander("⚙️ Фильтры (Рейтинг / Время)", expanded=False):
                col_f1, col_f2 = st.columns(2)
                with col_f1:
                    min_rating = st.slider("Мин. рейтинг", 0.0, 10.0, 0.0, 0.5, format="%.1f")
                with col_f2:
                    max_playtime = st.number_input("Макс. часов", min_value=0, value=0, help="0 - любое")

            col_btn1, col_btn2 = st.columns([5, 1])
            with col_btn2:
                submitted = st.form_submit_button("🔍", width='stretch')
    
    if submitted and query_text:
        st.session_state.last_query = query_text
        with st.spinner("Поиск..."):
            st.session_state.last_results = call_search_api(
                query=query_text, 
                limit=10, 
                min_rating=min_rating, 
                max_playtime=max_playtime
            )

    results = st.session_state.get('last_results')
    query = st.session_state.get('last_query')

    if results and query:
        st.subheader(f"Результаты: {query}")
        for res in results:
            with st.container(border=True):
                c1, c2 = st.columns([1, 5])
                with c1:
                    if res.get('cover_url'):
                        st.image(res['cover_url'], width='stretch')
                with c2:
                    st.subheader(res['title'])
                    meta = []
                    if res.get('rating'): meta.append(f"⭐ {res['rating']:.1f}")
                    if res.get('producer_name'): meta.append(f"🎮 {res['producer_name']}")
                    st.markdown(" • ".join(meta))
                    st.write(res['summary_text'][:200] + "...")
                    
                    if st.button("Подробнее", key=f"btn_{res['id']}"):
                        st.session_state.vn_id = res['id']
                        st.session_state.page = 'detail'
                        st.rerun()
    elif submitted and not results:
         st.warning("Ничего не найдено.")
    elif not results:
        st.markdown("<br><h5 style='text-align:center; color:#555'>Случайные кадры (нажмите, чтобы перейти)</h5>", unsafe_allow_html=True)
        
        # ИСПОЛЬЗУЕМ КЭШИРОВАННЫЕ ДАННЫЕ
        shots = st.session_state.random_shots_cache
        
        if shots:
            cols = st.columns(len(shots))
            for i, shot in enumerate(shots):
                with cols[i]:
                    st.image(shot['image_url'], width='stretch')
                    
                    # Кнопка с немедленным редиректом
                    if st.button("👀 Перейти", key=f"rand_shot_{i}", width='stretch'):
                        st.session_state.vn_id = shot['vn_id']
                        st.session_state.page = 'detail'
                        st.rerun()

def admin_page():
    is_edit = 'edit_vn_id' in st.session_state and st.session_state.edit_vn_id is not None
    vn_id = st.session_state.get('edit_vn_id')
    
    st.title(f"{'✏️ Редактирование' if is_edit else '➕ Добавление'} Новеллы")
    
    if is_edit and 'form_data' not in st.session_state:
        st.session_state.form_data = fetch_vn_detail(vn_id)
    
    data = st.session_state.get('form_data', {}) if is_edit else {}
    
    with st.form("admin_form"):
        col1, col2 = st.columns(2)
        with col1:
            title = st.text_input("Название", value=data.get('title', ''))
            orig_title = st.text_input("Ориг. название", value=data.get('original_title', ''))
            vndb_id = st.text_input("VNDB ID (например v17)", value=data.get('vndb_id', ''), help="Данные подтянутся автоматически")
        
        with col2:
            producer = st.text_input("Разработчик", value=data.get('producer_name', ''))
            cover = st.text_input("URL Обложки", value=data.get('cover_url', ''))
            tags_list = [t['name'] for t in data.get('tags', [])] if is_edit else []
            tags_str = st.text_input("Теги (через запятую)", value=", ".join(tags_list))

        summary = st.text_area("Сюжет", value=data.get('summary_text', ''), height=150)
        
        submitted = st.form_submit_button("Сохранить")
        
        if submitted:
            payload = {
                "title": title,
                "original_title": orig_title if orig_title else None,
                "summary_text": summary,
                "producer_name": producer,
                "vndb_id": vndb_id if vndb_id else None,
                "cover_url": cover if cover else None,
                "tags": [t.strip() for t in tags_str.split(',') if t.strip()],
                "rating": None, "avg_playtime_h": None
            }
            
            if is_edit:
                if update_vn_api(vn_id, payload):
                    st.success("Обновлено!")
                    del st.session_state.edit_vn_id
                    if 'form_data' in st.session_state: del st.session_state.form_data
                    st.session_state.page = 'search'
                    st.rerun()
            else:
                if create_vn_api(payload):
                    st.success("Создано!")
                    st.session_state.page = 'search'
                    st.rerun()

    if st.button("Отмена"):
        if 'edit_vn_id' in st.session_state: del st.session_state.edit_vn_id
        if 'form_data' in st.session_state: del st.session_state.form_data
        st.session_state.page = 'search'
        clear_main_state()
        st.rerun()

# --- 6. Точка входа ---
if 'page' not in st.session_state:
    st.session_state.page = 'search'

inject_custom_css()

# --- Навигация в сайдбаре ---
with st.sidebar:
    st.header("Навигация")
    if st.button("🔍 Поиск", width='stretch'):
        st.session_state.page = 'search'
        clear_main_state()
        if 'edit_vn_id' in st.session_state: del st.session_state.edit_vn_id
        st.rerun()
    if st.button("🛠️ Админка", width='stretch'):
        st.session_state.page = 'admin'
        clear_main_state()
        if 'edit_vn_id' in st.session_state: del st.session_state.edit_vn_id
        st.rerun()

# --- Роутинг ---
if st.session_state.page == 'search':
    main_search_page()
elif st.session_state.page == 'detail':
    if 'vn_id' in st.session_state:
        vn_data = fetch_vn_detail(st.session_state.vn_id)
        if vn_data:
            display_detail_page(vn_data)
        else:
            st.session_state.page = 'search'
            st.rerun()
elif st.session_state.page == 'admin':
    admin_page()