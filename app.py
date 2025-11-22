import streamlit as st
import pandas as pd
import feedparser
import requests
from bs4 import BeautifulSoup
from openai import OpenAI
import time
import json

# ============================================
# 1. KONFIGURÁCIA
# ============================================
# 🔴🔴🔴 SEM VLOŽTE VÁŠ KĽÚČ 🔴🔴🔴

OPENAI_API_KEY = st.secrets["OPENAI_API_KEY"]

st.set_page_config(page_title="Slovenský Ground News", page_icon="🌍", layout="wide")

st.markdown("""
    <style>
    .block-container {padding-top: 1rem; padding-bottom: 5rem;}
    header {visibility: hidden;}
    .stButton button {width: 100%;}
    /* Jemný tieň pre karty */
    div[data-testid="stVerticalBlock"] > div[style*="border"] {
        box-shadow: 0 4px 6px -1px rgba(0, 0, 0, 0.1);
    }
    </style>
""", unsafe_allow_html=True)

# ============================================
# 2. BACKEND (SCRAPER + AI)
# ============================================

def get_metadata(url):
    """Získa obrázok a popis z webu."""
    headers = {'User-Agent': 'Mozilla/5.0 (Compatible; NewsBot/1.0)'}
    summary = ""
    image_url = None
    try:
        r = requests.get(url, headers=headers, timeout=1.5)
        if r.status_code == 200:
            soup = BeautifulSoup(r.content, 'html.parser')
            
            meta_desc = soup.find("meta", property="og:description")
            if meta_desc and meta_desc.get("content"): summary = meta_desc["content"]
            
            meta_img = soup.find("meta", property="og:image")
            if meta_img and meta_img.get("content"): image_url = meta_img["content"]
    except:
        pass
    return summary, image_url

# CACHING: Dáta sa stiahnu len raz za hodinu
@st.cache_data(ttl=3600, show_spinner=False)
def load_news_data():
    # --- A. SCRAPER ---
    rss_urls = [
        "https://dennikn.sk/feed",
        "https://www.teraz.sk/rss/slovensko.rss",
        "https://spravy.pravda.sk/domace/rss/xml/"
    ]
    
    all_articles = []
    progress_text = "Sťahujem správy a metadáta..."
    my_bar = st.progress(0, text=progress_text)

    for i, url in enumerate(rss_urls):
        feed = feedparser.parse(url)
        # Berieme 20 článkov, aby sme mali dosť materiálu
        for entry in feed.entries[:20]:
            link = entry.link
            web_summary, web_image = get_metadata(link)
            
            all_articles.append({
                "Zdroj": feed.feed.get("title", "Neznámy"),
                "Titulok": entry.title,
                "Zhrnutie": web_summary if web_summary else entry.get("summary", ""),
                "Link": link,
                "Obrazok": web_image
            })
        my_bar.progress((i + 1) / len(rss_urls), text=progress_text)
    
    my_bar.empty()
    
    # --- B. PRÍPRAVA PRE AI ---
    df = pd.DataFrame(all_articles)
    df = df.drop_duplicates(subset=['Titulok', 'Zdroj'])
    
    def clean_source(name):
        if "Denník N" in name: return "Denník N"
        if "Pravda" in name: return "Pravda"
        if "TERAZ" in name: return "Teraz.sk"
        return name
    df['Zdroj'] = df['Zdroj'].apply(clean_source)

    articles_text = ""
    for index, row in df.iterrows():
        img = f" | IMG: {row['Obrazok']}" if row['Obrazok'] else ""
        articles_text += f"ID: {index} | Zdroj: {row['Zdroj']} | Titulok: {row['Titulok']} | Link: {row['Link']}{img}\n"

    # --- C. AI ANALÝZA (ORGANICKÝ PROMPT) ---
    system_prompt = """
    You are the Editor-in-Chief of 'Ground News Slovakia'.
    Your task is to generate a comprehensive news feed based on the provided articles.

    GOAL: Create a JSON object containing a list of "events".

    RULES FOR EVENT CREATION:
    1.  **Organic Grouping:** Do not target a specific number of events. If there are 3 big stories, show 3. If there are 20, show 20. Capture EVERYTHING that is news.
    2.  **Action & Reaction:** Group articles that describe the same core incident. (e.g., "Parliament passes law" AND "Opposition protests law" = SAME EVENT).
    3.  **Single-Source Stories (Blindspots):** If a story is reported by ONLY ONE source (e.g., an investigative report by Denník N that others ignored), YOU MUST INCLUDE IT as its own event. Do not delete it just because it has no pair.
    4.  **Ignore Noise:** Only exclude items that are clearly NOT news (e.g., "Daily Horoscope", "Weather Forecast for next week" - unless it's a disaster).

    JSON STRUCTURE:
    {
        "events": [
            {
                "headline": "Concise, objective headline (Slovak)",
                "summary": "2-sentence summary of the event (Slovak).",
                "main_image": "The best image URL available. If none, null.",
                "articles": [
                    {"source": "Source Name", "title": "Article Title", "url": "Link", "bias": "Left/Right/Center"}
                ]
            }
        ]
    }
    
    BIAS SETTINGS:
    - Denník N = Left
    - Pravda = Right
    - Teraz.sk = Center
    """

    client = OpenAI(api_key=OPENAI_API_KEY)
    
    try:
        response = client.chat.completions.create(
            model="gpt-4o",
            response_format={"type": "json_object"},
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": f"News feed content:\n{articles_text}"}
            ],
            temperature=0.2 # Nízka kreativita, vysoká presnosť
        )
        return json.loads(response.choices[0].message.content)
    except Exception as e:
        st.error(f"Chyba AI: {e}")
        return None

# ============================================
# 3. FRONTEND (UI)
# ============================================

c1, c2 = st.columns([3, 1])
with c1:
    st.title("🌍 Slovenský Ground News")
with c2:
    if st.button("🔄 Obnoviť správy"):
        load_news_data.clear()
        st.rerun()

with st.spinner("Analyzujem dnešné dianie..."):
    if "sem_vlozte" in OPENAI_API_KEY:
        st.error("⚠️ Vložte API Kľúč do kódu!")
        data = None
    else:
        data = load_news_data()

if data and "events" in data:
    events = data["events"]
    
    # Zoradenie: Najprv veľké témy (viac článkov), potom exkluzívne (1 článok)
    events.sort(key=lambda x: len(x["articles"]), reverse=True)
    
    for event in events:
        with st.container(border=True):
            col_img, col_text = st.columns([1, 3])
            
            with col_img:
                if event.get("main_image"):
                    st.image(event["main_image"], use_container_width=True)
                else:
                    st.markdown("📷") # Placeholder

            with col_text:
                # Nadpis + Zhrnutie
                st.subheader(event["headline"])
                st.write(event["summary"])
                
                # Bias Bar výpočet
                arts = event["articles"]
                l = sum(1 for a in arts if a['bias'] == 'Left')
                c = sum(1 for a in arts if a['bias'] == 'Center')
                r = sum(1 for a in arts if a['bias'] == 'Right')
                total = l + c + r
                
                if total > 0:
                    l_p, c_p, r_p = (l/total)*100, (c/total)*100, (r/total)*100
                    
                    # Vizuálny Bias Bar
                    st.markdown(f"""
                        <div style="display:flex; height:8px; width:100%; margin:10px 0; border-radius:4px; overflow:hidden;">
                            <div style="width:{l_p}%; background:#3b82f6;" title="Denník N"></div>
                            <div style="width:{c_p}%; background:#9ca3af;" title="Teraz.sk"></div>
                            <div style="width:{r_p}%; background:#ef4444;" title="Pravda"></div>
                        </div>
                        <div style="font-size:12px; color:gray; display:flex; justify-content:space-between; margin-bottom:10px;">
                            <span style="color:#3b82f6">🔵 Ľavica ({int(l_p)}%)</span>
                            <span style="color:#6b7280">⚪ Stred ({int(c_p)}%)</span>
                            <span style="color:#ef4444">🔴 Pravica ({int(r_p)}%)</span>
                        </div>
                    """, unsafe_allow_html=True)

                # Zdroje (Pekne vypísané pod sebou)
                for a in arts:
                    icon = "🔵" if a['bias'] == "Left" else ("🔴" if a['bias'] == "Right" else "⚪")
                    st.markdown(f"{icon} [{a['source']}: **{a['title']}**]({a['url']})")

elif data:
    st.info("Dnes sa nenašli žiadne správy.")