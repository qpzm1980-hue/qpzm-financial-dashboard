import datetime
import streamlit as st
import pandas as pd
import numpy as np
import yfinance as yf
import FinanceDataReader as fdr
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import urllib.request
import urllib.parse
import json
import re
import time
import requests
import zipfile
import io
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from dashboard_config import get_setting
from financial_sources import fetch_naver_quarters
from dashboard_core import (calculate_price_indicators, build_price_chart, relative_returns,
                            financial_metrics, parse_dart_report, dart_quarters, sec_quarters)

# 페이지 설정
st.set_page_config(page_title="글로벌 종합 금융 프로 터미널", layout="wide", initial_sidebar_state="expanded")

# ==================== 0. 정크 종목 및 코넥스 필터 ====================
def is_valid_normal_stock(name: str, code: str, curr_volume: float, curr_amount: float, market: str = "") -> bool:
    if curr_volume <= 0 or curr_amount <= 0: return False
    if not (str(code).isdigit() and len(str(code)) == 6): return False
    # 🎯 코넥스(KONEX) 제외: KOSPI, KOSDAQ만 허용
    if str(market).strip().upper() == "KONEX": return False
    name_clean = str(name).strip()
    if any(k in name_clean for k in ["스팩", "기업인수목적", "리츠", "REIT", "인프라", "투융자"]): return False
    if re.search(r'(우|우B|우C|우\(전환\))$', name_clean): return False
    if any(k in name_clean for k in ["(관리)", "(정매)", "(환기)", "정리매매"]): return False
    return True

# ==================== 텔레그램 발송 ====================
def send_telegram_message(message: str) -> bool:
    bot_token = get_setting("TELEGRAM_BOT_TOKEN", None)
    chat_id = get_setting("TELEGRAM_CHAT_ID", None)
    if not bot_token or not chat_id: return False
    try:
        url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
        payload = {"chat_id": str(chat_id).strip(), "text": message, "parse_mode": "Markdown"}
        req = urllib.request.Request(url, data=json.dumps(payload).encode('utf-8'), headers={'Content-Type': 'application/json'})
        with urllib.request.urlopen(req, timeout=5) as response:
            return response.status == 200
    except Exception: return False

# ==================== 세션 상태 초기화 ====================
if "category_radio" not in st.session_state: st.session_state["category_radio"] = "국내주식 (KRX)"
if "custom_stock_name" not in st.session_state: st.session_state["custom_stock_name"] = None
if "custom_stock_code" not in st.session_state: st.session_state["custom_stock_code"] = None
if "tab_selector" not in st.session_state: st.session_state["tab_selector"] = "📊 인터랙티브 종합 차트"
if "scan_results_df" not in st.session_state: st.session_state["scan_results_df"] = None
if "scan_results_date" not in st.session_state: st.session_state["scan_results_date"] = None
if "last_scanned_params" not in st.session_state: st.session_state["last_scanned_params"] = None
if "dormant_scan_results" not in st.session_state: st.session_state["dormant_scan_results"] = None
if "dormant_scan_date" not in st.session_state: st.session_state["dormant_scan_date"] = None
if "dormant_params" not in st.session_state: st.session_state["dormant_params"] = None

def select_scanner_stock(name, code):
    st.session_state["category_radio"] = "국내주식 (KRX)"
    st.session_state["custom_stock_name"] = name
    st.session_state["custom_stock_code"] = code
    st.session_state["tab_selector"] = "📊 인터랙티브 종합 차트"

# ==================== 1. 비공개 인증 ====================
def check_password():
    if st.session_state.get("authenticated", False): return True
    app_pwd = get_setting("APP_PASSWORD", None)
    if not app_pwd: return True
    st.markdown("<h2 style='text-align: center;'>🔒 프라이빗 금융 대시보드</h2>", unsafe_allow_html=True)
    _, col, _ = st.columns([1, 2, 1])
    with col:
        user_input = st.text_input("접속 비밀번호", type="password")
        if st.button("대시보드 접속", width="stretch"):
            if str(user_input).strip() == str(app_pwd).strip():
                st.session_state["authenticated"] = True
                st.rerun()
            else: st.error("❌ 비밀번호 불일치")
    return False

if not check_password(): st.stop()

# ==================== 2. UI 스타일링 ====================
st.markdown("""
<style>
    .signal-badge-bull { background-color: rgba(38, 166, 154, 0.2); color: #26A69A; padding: 4px 8px; border-radius: 4px; font-weight: bold; font-size: 0.85rem; }
    .signal-badge-bear { background-color: rgba(239, 83, 80, 0.2); color: #EF5350; padding: 4px 8px; border-radius: 4px; font-weight: bold; font-size: 0.85rem; }
    .signal-badge-neutral { background-color: rgba(255, 255, 255, 0.1); color: #B2B5BE; padding: 4px 8px; border-radius: 4px; font-size: 0.85rem; }
</style>
""", unsafe_allow_html=True)

st.title("📈 글로벌 종합 금융 인텔리전스 대시보드")

@st.cache_data(ttl=3600)
def get_krx_stocks():
    try:
        df = fdr.StockListing('KRX')
        if 'Market' in df.columns:
            df = df[df['Market'].str.upper() != 'KONEX']
        df = df.sort_values(by='Marcap', ascending=False).head(150)
        return dict(zip(df['Name'], df['Code']))
    except Exception: return {"SK하이닉스": "000660", "삼성전자": "005930", "LG에너지솔루션": "373220", "현대차": "005380"}

def get_us_stocks():
    return {
        "TSLA - Tesla": "TSLA", "META - Meta Platforms": "META", "AAPL - Apple": "AAPL",
        "GOOGL - Alphabet (Google)": "GOOGL", "AMZN - Amazon": "AMZN", "NVDA - NVIDIA": "NVDA",
        "MSFT - Microsoft": "MSFT", "PLTR - Palantir Technologies": "PLTR", "AMD - Advanced Micro Devices": "AMD",
        "NFLX - Netflix": "NFLX", "INTC - Intel": "INTC", "CPNG - Coupang": "CPNG", "LLY - Eli Lilly": "LLY",
        "SPCX - SpaceX": "SPCX",
        "ANT - Anthropic": "ANT",
        "AVGO - Broadcom": "AVGO",
        "BRK-B - Berkshire Hathaway": "BRK-B",
        "WMT - Walmart": "WMT",
        "MU - Micron Technology": "MU",
        "V - Visa": "V",
        "JPM - JPMorgan Chase": "JPM",
        "JNJ - Johnson & Johnson": "JNJ",
        "XOM - Exxon Mobil": "XOM",
        "MA - Mastercard": "MA",
        "ABBV - AbbVie": "ABBV",
        "CSCO - Cisco": "CSCO",
        "COST - Costco": "COST",
        "KO - Coca-Cola": "KO",
        "PG - Procter & Gamble": "PG",
        "CVX - Chevron": "CVX",
        "PANW - Palo Alto Networks": "PANW",
        "GE - General Electric": "GE",
        "ORCL - Oracle": "ORCL",
        "MRK - Merck": "MRK",
        "HD - Home Depot": "HD",
        "BAC - Bank of America": "BAC",
        "UNH - UnitedHealth": "UNH",
        "PM - Philip Morris International": "PM",
        "RTX - RTX": "RTX",
        "IBM - IBM": "IBM",
        "AMGN - Amgen": "AMGN",
        "MS - Morgan Stanley": "MS",
        "TMO - Thermo Fisher Scientific": "TMO",
        "CAT - Caterpillar": "CAT",
        "ANET - Arista Networks": "ANET",
        "CRWD - CrowdStrike": "CRWD",
        "TXN - Texas Instruments": "TXN",
        "AMAT - Applied Materials": "AMAT",
        "GS - Goldman Sachs": "GS",
        "DIS - Walt Disney": "DIS",
        "WFC - Wells Fargo": "WFC",
        "LRCX - Lam Research": "LRCX",
        "MCD - McDonald": "MCD",
        "VZ - Verizon": "VZ",
        "AXP - American Express": "AXP",
        "GILD - Gilead Sciences": "GILD",
        "PEP - Pepsico": "PEP",
        "GEV - GE Vernova": "GEV",
        "DELL - Dell": "DELL",
        "WELL - Welltower": "WELL",
        "ABT - Abbott Laboratories": "ABT",
        "APH - Amphenol": "APH",
        "KLAC - KLA": "KLAC",
        "C - Citigroup": "C",
        "UNP - Union Pacific Corporation": "UNP",
        "NEE - Nextera Energy": "NEE",
        "TMUS - T-Mobile US": "TMUS",
        "DE - Deere & Company (John Deere)": "DE",
        "BLK - BlackRock": "BLK",
        "QCOM - QUALCOMM": "QCOM",
        "DHR - Danaher": "DHR",
        "ADI - Analog Devices": "ADI",
        "SCHW - Charles Schwab": "SCHW",
        "PFE - Pfizer": "PFE",
        "T - AT&T": "T",
        "TJX - TJX Companies": "TJX",
        "COP - ConocoPhillips": "COP",
        "APP - AppLovin": "APP",
        "ISRG - Intuitive Surgical": "ISRG",
        "LMT - Lockheed Martin": "LMT",
        "MRVL - Marvell Technology": "MRVL",
        "BX - Blackstone Group": "BX",
        "VRTX - Vertex Pharmaceuticals": "VRTX",
        "CRM - Salesforce": "CRM",
        "IBKR - Interactive Brokers": "IBKR",
        "SPGI - S&P Global": "SPGI",
        "PGR - Progressive": "PGR",
        "FTNT - Fortinet": "FTNT",
        "PLD - Prologis": "PLD",
        "NET - Cloudflare": "NET",
        "MO - Altria Group": "MO",
        "LOW - Lowe's Companies": "LOW",
        "MCK - McKesson": "MCK",
        "BA - Boeing": "BA",
        "ADP - Automatic Data Processing": "ADP",
        "UBER - Uber": "UBER",
        "SBUX - Starbucks": "SBUX",
        "WDC - Western Digital": "WDC",
        "PH - Parker-Hannifin": "PH",
        "SCCO - Southern Copper": "SCCO",
        "CME - CME Group": "CME"
    }

# 사이드바
st.sidebar.header("🕹️ 컨트롤 패널")
input_mode = st.sidebar.radio("🔍 종목 선택 방식", ["목록에서 선택", "티커 직접 입력"], index=0)

if input_mode == "목록에서 선택":
    category = st.sidebar.radio("🌐 자산 카테고리", ["국내주식 (KRX)", "해외주식 (US Custom)", "채권 (Bonds)", "원자재 (Commodity)", "환율 (Forex)", "암호화폐 (Crypto)"], key="category_radio")
    if category == "국내주식 (KRX)":
        STOCKS = get_krx_stocks()
        if st.session_state["custom_stock_name"] and st.session_state["custom_stock_code"]:
            STOCKS = {st.session_state["custom_stock_name"]: st.session_state["custom_stock_code"], **STOCKS}
        currency_symbol = "원"
    elif category == "해외주식 (US Custom)": STOCKS, currency_symbol = get_us_stocks(), "USD"
    elif category == "채권 (Bonds)": STOCKS, currency_symbol = {"TLT": "TLT", "^TNX": "^TNX"}, "USD"
    elif category == "원자재 (Commodity)": STOCKS, currency_symbol = {"Gold": "GC=F", "WTI": "CL=F"}, "USD"
    elif category == "환율 (Forex)": STOCKS, currency_symbol = {"USD/KRW": "USD/KRW", "JPY/KRW": "JPY/KRW"}, "원"
    else: STOCKS, currency_symbol = {"BTC/USD": "BTC/USD", "ETH/USD": "ETH/USD"}, "USD"

    options_list = list(STOCKS.keys())
    default_target = st.session_state.get("custom_stock_name")
    selected_idx = options_list.index(default_target) if (default_target and default_target in options_list) else 0
    selected_name = st.sidebar.selectbox("🔎 종목/자산 선택", options=options_list, index=selected_idx)
    selected_code = STOCKS[selected_name]
    if selected_code == '^TNX':
        currency_symbol = '%'
else:
    direct_ticker = st.sidebar.text_input("📝 티커 직접 입력 (예: 000660, 005930, TSLA, META)", value="000660").strip()
    selected_name = f"Custom: {direct_ticker}"
    selected_code = direct_ticker.upper()
    if not selected_code:
        st.info("종목 코드 또는 티커를 입력해 주세요.")
        st.stop()
    currency_symbol = "원" if (direct_ticker.isdigit() or "KRW" in direct_ticker) else "USD"

# ⏱️ 일봉: 1년, 주봉: 3년, 월봉: 5년 기본
tf_config = {
    "일봉": {"default": "1년", "options": ["1달", "6개월", "1년", "3년", "5년", "10년", "최대(All)"], "interval": "1d"},
    "주봉": {"default": "3년", "options": ["6개월", "1년", "3년", "5년", "10년", "최대(All)"], "interval": "1wk"},
    "월봉": {"default": "5년", "options": ["1년", "3년", "5년", "10년", "최대(All)"], "interval": "1mo"}
}

st.sidebar.markdown("---")
st.sidebar.subheader("⏱️ 차트 주기 & 기간")
timeframe = st.sidebar.radio("📊 차트 주기", list(tf_config.keys()), index=0)
current_cfg = tf_config[timeframe]

selected_period = st.sidebar.select_slider(
    "📅 조회 기간", 
    options=current_cfg["options"], 
    value=current_cfg["default"],
    key=f"slider_period_{timeframe}"
)

st.sidebar.markdown("---")
st.sidebar.subheader("📐 보조지표 표시")
show_ma = st.sidebar.checkbox("이동평균선 (20/50/100/200)", value=True)
show_bb = st.sidebar.checkbox("볼린저 밴드 (20, 2)", value=False)
show_rsi = st.sidebar.checkbox("RSI (14)", value=True)
show_macd = st.sidebar.checkbox("MACD (12, 26, 9)", value=True)

if get_setting("DART_API_KEY"):
    st.sidebar.success("🏛️ DART 연결 설정됨")

if st.sidebar.button("🔄 최신 시세 강제 갱신"):
    st.cache_data.clear()
    st.rerun()

# ==================== 데이터 계산 ====================
days_calc = {"1달": 30, "6개월": 180, "1년": 365, "3년": 365*3, "5년": 365*5, "10년": 365*10}

@st.cache_data(ttl=60)
def load_and_calculate_data(code, tf, period_str):
    today = datetime.date.today()
    warmup = {"일봉": 400, "주봉": 1600, "월봉": 6500}[tf]
    start = "1990-01-01" if period_str == "최대(All)" else today - datetime.timedelta(days=days_calc[period_str] + warmup)
    try:
        raw = fdr.DataReader(code, start)
    except Exception:
        raw = pd.DataFrame()
    if raw is None or raw.empty:
        aliases = {"USD/KRW": "KRW=X", "JPY/KRW": "JPYKRW=X", "BTC/USD": "BTC-USD", "ETH/USD": "ETH-USD", "KS11": "^KS11", "US500": "^GSPC", "IXIC": "^IXIC"}
        ticker = aliases.get(code, code + ".KS" if str(code).isdigit() else code)
        raw = yf.Ticker(ticker).history(start=str(start), auto_adjust=True, timeout=10)
    data = calculate_price_indicators(raw, tf)
    if not data.empty and period_str != "최대(All)":
        data = data.loc[data.index >= pd.Timestamp(today - datetime.timedelta(days=days_calc[period_str]))]
    return data

# ==================== 🏛️ 국내 DART 2015~현재 전 기간 완벽 추출 엔진 ====================
@st.cache_data(ttl=86400)
def get_dart_corp_code_map(dart_key):
    try:
        url = f"https://opendart.fss.or.kr/api/corpCode.xml?crtfc_key={dart_key}"
        resp = requests.get(url, timeout=12)
        if resp.status_code == 200:
            with zipfile.ZipFile(io.BytesIO(resp.content)) as z:
                xml_data = z.read('CORPCODE.xml')
                tree = ET.fromstring(xml_data)
                code_map = {}
                for item in tree.findall('list'):
                    c_code = item.findtext('corp_code')
                    s_code = item.findtext('stock_code')
                    if s_code and len(s_code.strip()) == 6:
                        code_map[s_code.strip()] = c_code.strip()
                return code_map
    except Exception: pass
    return {}

def fetch_single_dart_report(args):
    dart_key, corp_code, year, report_code, end_day, quarter = args
    for fs_div in ("CFS", "OFS"):
        try:
            response = requests.get("https://opendart.fss.or.kr/api/fnlttSinglAcntAll.json", params={
                "crtfc_key": dart_key, "corp_code": corp_code, "bsns_year": year,
                "reprt_code": report_code, "fs_div": fs_div}, timeout=8)
            response.raise_for_status()
            payload = response.json()
            if payload.get("status") != "000":
                continue
            record = parse_dart_report(payload.get("list", []), year, quarter, fs_div)
            if any(pd.notna(record[key]) for key in record if key.endswith('_Eok') or key.endswith('_cumulative')):
                return pd.Timestamp(f"{year}-{end_day}"), record
        except (requests.RequestException, ValueError):
            continue
    return None

@st.cache_data(ttl=3600)
def load_korean_backup_financials(code):
    try:
        return fetch_naver_quarters(code)
    except (requests.RequestException, ValueError):
        return {}

@st.cache_data(ttl=86400)
def get_sec_cik_map(user_agent):
    try:
        headers = {'User-Agent': user_agent}
        r = requests.get('https://www.sec.gov/files/company_tickers.json', headers=headers, timeout=5)
        if r.status_code == 200:
            data = r.json()
            return {v['ticker'].upper(): str(v['cik_str']) for v in data.values()}
    except Exception: pass
    return {
        "TSLA": "1318605", "META": "1326801", "AAPL": "320193", "NVDA": "1045810",
        "MSFT": "789019", "AMZN": "1018724", "GOOGL": "1652044", "GOOG": "1652044",
        "PLTR": "1321655", "AMD": "2488", "NFLX": "1065280", "INTC": "50863", "CPNG": "1834584", "LLY": "59478"
    }

@st.cache_data(ttl=7200)
def load_sec_edgar_10y_financials(ticker_symbol):
    user_agent = str(get_setting("SEC_USER_AGENT", "")).strip()
    if user_agent:
        cik = get_sec_cik_map(user_agent).get(ticker_symbol.upper().strip())
        if cik:
            try:
                response = requests.get(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik.zfill(10)}.json", headers={"User-Agent": user_agent}, timeout=10)
                response.raise_for_status()
                result = sec_quarters(response.json().get('facts', {}).get('us-gaap', {}))
                if not result.empty:
                    result.attrs['source'] = 'SEC EDGAR'
                    return result
            except (requests.RequestException, ValueError):
                pass
    try:
        raw = yf.Ticker(ticker_symbol).quarterly_financials
        if raw is not None and not raw.empty:
            quarters = raw.T.sort_index()
            quarters.index = pd.to_datetime(quarters.index)
            result = pd.DataFrame(index=quarters.index)
            mapping = {'Revenue_Eok': ['Total Revenue', 'Operating Revenue', 'Revenue'],
                       'NetIncome_Eok': ['Net Income', 'Net Income Common Stockholders'],
                       'OperatingIncome_Eok': ['Operating Income']}
            for column, names in mapping.items():
                for name in names:
                    if name in quarters:
                        result[column] = quarters[name] / 1_000_000_000
                        break
            result = financial_metrics(result.dropna(how='all'))
            result.attrs['source'] = 'Yahoo Finance (분기 실적)'
            return result
    except Exception:
        pass
    return pd.DataFrame()

@st.cache_data(ttl=7200)
def load_global_full_history_financials(code):
    if not (str(code).isdigit() and len(str(code)) == 6):
        return load_sec_edgar_10y_financials(code)
    dart_key = str(get_setting("DART_API_KEY", "")).strip()
    reports = {}
    if dart_key:
        corp_code = get_dart_corp_code_map(dart_key).get(str(code))
        if corp_code:
            today = datetime.date.today()
            tasks = [(dart_key, corp_code, year, report, end_day, quarter)
                     for year in range(2015, today.year + 1)
                     for report, end_day, quarter in [("11013", "03-31", 1), ("11012", "06-30", 2), ("11014", "09-30", 3), ("11011", "12-31", 4)]
                     if datetime.date.fromisoformat(f"{year}-{end_day}") <= today]
            with ThreadPoolExecutor(max_workers=4) as executor:
                for item in executor.map(fetch_single_dart_report, tasks):
                    if item is not None:
                        reports[item[0]] = item[1]
    result = dart_quarters(reports)
    if not result.empty:
        result.attrs['source'] = '금융감독원 Open DART'
        return result
    backup = load_korean_backup_financials(code)
    result = financial_metrics(pd.DataFrame.from_dict(backup, orient='index'))
    result.attrs['source'] = '네이버 금융 (발표된 분기 실적)'
    return result

# ==================== ⚡ 사용자 맞춤 조건 수급 돌파 스캐너 (코넥스 제외) ====================
@st.cache_data(ttl=300)
def scan_custom_volume_surge(lookback_days, threshold_won, min_chg_rate=0.0):
    try:
        today = datetime.date.today()
        sample_hist = fdr.DataReader("005930", today - datetime.timedelta(days=15))
        scan_date = sample_hist.index[-1].strftime('%Y-%m-%d') if (sample_hist is not None and not sample_hist.empty) else str(today)
        df_krx = fdr.StockListing('KRX')
        if df_krx.empty: return pd.DataFrame(), scan_date

        # 🎯 1차 코넥스 필터링
        if 'Market' in df_krx.columns:
            df_krx = df_krx[df_krx['Market'].str.upper() != 'KONEX'].copy()

        amt_col = next((c for c in ['Amount', 'TradeValue', 'amount', 'VolumeValue'] if c in df_krx.columns), None)
        if amt_col is None and 'Volume' in df_krx.columns and 'Close' in df_krx.columns:
            df_krx['Estimated_Amount'] = df_krx['Volume'] * df_krx['Close']
            amt_col = 'Estimated_Amount'
        if amt_col is None: return pd.DataFrame(), scan_date

        vol_col = 'Volume' if 'Volume' in df_krx.columns else None
        targets = df_krx[df_krx[amt_col] >= threshold_won].copy()
        if targets.empty: return pd.DataFrame(), scan_date

        results = []
        start_date = today - datetime.timedelta(days=int(lookback_days * 1.8) + 25)

        for _, row in targets.iterrows():
            code = str(row['Code']).zfill(6)
            name = row['Name']
            curr_amount = row[amt_col]
            curr_vol = row[vol_col] if vol_col else 1.0
            marcap_val = row.get('Marcap', 0)
            market_val = row.get('Market', 'KRX')
            
            if not is_valid_normal_stock(name, code, curr_vol, curr_amount, market_val): continue

            try:
                hist = fdr.DataReader(code, start_date)
                if hist is not None and len(hist) >= lookback_days + 1 and hist['Volume'].iloc[-1] > 0:
                    amounts = hist['Amount'] if 'Amount' in hist.columns and hist['Amount'].iloc[-1] > 0 else hist['Close'] * hist['Volume']
                    actual_lookback = min(lookback_days, len(amounts) - 1)
                    prev_period_amounts = amounts.iloc[-(actual_lookback + 1):-1]
                    max_period_amt = prev_period_amounts.max()
                    avg_period_amt = prev_period_amounts.mean()
                    yesterday_amt = prev_period_amounts.iloc[-1]

                    if max_period_amt < threshold_won and curr_amount > yesterday_amt:
                        curr_close = hist['Close'].iloc[-1]
                        prev_close = hist['Close'].iloc[-2]
                        real_chg_rate = ((curr_close - prev_close) / prev_close) * 100 if prev_close != 0 else 0.0
                        if real_chg_rate >= min_chg_rate:
                            surge_ratio = (curr_amount / avg_period_amt) * 100 if avg_period_amt > 0 else 999.0
                            results.append({
                                'Code': code, 'Name': name, 'Close': curr_close, 'ChgRate': real_chg_rate,
                                '당일거래대금(억원)': round(curr_amount / 100_000_000, 1),
                                '어제거래대금(억원)': round(yesterday_amt / 100_000_000, 1),
                                f'{lookback_days}일평균(억원)': round(avg_period_amt / 100_000_000, 1),
                                '수급폭증률': round(surge_ratio, 0), '시가총액(억원)': round(marcap_val / 100_000_000, 0),
                                'Market': market_val
                            })
            except Exception: continue

        if not results: return pd.DataFrame(), scan_date
        return pd.DataFrame(results).sort_values(by='당일거래대금(억원)', ascending=False), scan_date
    except Exception as error:
        raise RuntimeError('종목 스캔 데이터를 가져오지 못했습니다. 잠시 후 다시 시도해 주세요.') from error

# ==================== 🧊 장기 초소외주 스캐너 (코넥스 제외, KOSPI/KOSDAQ 전용) ====================
@st.cache_data(ttl=600)
def scan_dormant_stocks(lookback_days, max_cap_won, min_marcap_eok, max_marcap_eok):
    try:
        today = datetime.date.today()
        sample_hist = fdr.DataReader("005930", today - datetime.timedelta(days=15))
        scan_date = sample_hist.index[-1].strftime('%Y-%m-%d') if (sample_hist is not None and not sample_hist.empty) else str(today)
        df_krx = fdr.StockListing('KRX')
        if df_krx.empty: return pd.DataFrame(), scan_date

        # 🎯 1차 코넥스 원천 배제
        if 'Market' in df_krx.columns:
            df_krx = df_krx[df_krx['Market'].str.upper() != 'KONEX'].copy()

        amt_col = next((c for c in ['Amount', 'TradeValue', 'amount', 'VolumeValue'] if c in df_krx.columns), None)
        if amt_col is None and 'Volume' in df_krx.columns and 'Close' in df_krx.columns:
            df_krx['Estimated_Amount'] = df_krx['Volume'] * df_krx['Close']
            amt_col = 'Estimated_Amount'

        if amt_col is None:
            raise ValueError('거래대금 열이 없습니다.')
        vol_col = 'Volume' if 'Volume' in df_krx.columns else None
        min_marcap_won = min_marcap_eok * 100_000_000
        max_marcap_won = max_marcap_eok * 100_000_000
        cands = df_krx[(df_krx[amt_col] < max_cap_won) & (df_krx['Marcap'] >= min_marcap_won) & (df_krx['Marcap'] <= max_marcap_won)].copy()
        if cands.empty: return pd.DataFrame(), scan_date

        results = []
        start_date = today - datetime.timedelta(days=int(lookback_days * 1.8) + 30)
        sample_cands = cands.sort_values(by='Marcap', ascending=False).head(150)

        for _, row in sample_cands.iterrows():
            code = str(row['Code']).zfill(6)
            name = row['Name']
            marcap_val = row.get('Marcap', 0)
            curr_amt_krx = row[amt_col]
            curr_vol_krx = row[vol_col] if vol_col else 1.0
            market_val = row.get('Market', 'KRX')
            
            if not is_valid_normal_stock(name, code, curr_vol_krx, curr_amt_krx, market_val): continue

            try:
                hist = fdr.DataReader(code, start_date)
                if hist is not None and len(hist) >= lookback_days and hist['Volume'].iloc[-1] > 0:
                    amounts = hist['Amount'] if 'Amount' in hist.columns and hist['Amount'].iloc[-1] > 0 else hist['Close'] * hist['Volume']
                    actual_lookback = min(lookback_days, len(amounts))
                    period_amounts = amounts.iloc[-actual_lookback:]
                    max_amt = period_amounts.max()
                    avg_amt = period_amounts.mean()
                    curr_amt = period_amounts.iloc[-1]

                    if max_amt < max_cap_won:
                        curr_close = hist['Close'].iloc[-1]
                        prev_close = hist['Close'].iloc[-2] if len(hist) > 1 else curr_close
                        real_chg_rate = ((curr_close - prev_close) / prev_close) * 100 if prev_close != 0 else 0.0
                        results.append({
                            'Code': code, 'Name': name, 'Close': curr_close, 'ChgRate': real_chg_rate,
                            f'{lookback_days}일최대거래대금(억원)': round(max_amt / 100_000_000, 1),
                            f'{lookback_days}일평균거래대금(억원)': round(avg_amt / 100_000_000, 2),
                            '당일거래대금(억원)': round(curr_amt / 100_000_000, 2),
                            '시가총액(억원)': round(marcap_val / 100_000_000, 0),
                            'Market': market_val
                        })
            except Exception: continue

        if not results: return pd.DataFrame(), scan_date
        return pd.DataFrame(results).sort_values(by=f'{lookback_days}일평균거래대금(억원)', ascending=True), scan_date
    except Exception as error:
        raise RuntimeError('종목 스캔 데이터를 가져오지 못했습니다. 잠시 후 다시 시도해 주세요.') from error

# ==================== 본문 렌더링 ====================
try:
    display_df = load_and_calculate_data(selected_code, timeframe, selected_period)
    
    if display_df is None or display_df.empty:
        st.error(f"티커 '{selected_code}'의 데이터를 가져올 수 없습니다.")
    else:
        latest_close = float(display_df['Close'].iloc[-1])
        prev_close = float(display_df['Close'].iloc[-2]) if len(display_df) > 1 else latest_close
        price_chg = latest_close - prev_close
        price_chg_pct = (price_chg / prev_close) * 100 if prev_close != 0 else 0

        integer_price = str(selected_code).isdigit() and len(str(selected_code)) == 6
        formatted_close = f"{latest_close:,.0f}" if integer_price else f"{latest_close:,.2f}"
        delta_str = (f"{price_chg:+,.0f}" if integer_price else f"{price_chg:+,.2f}") + f" ({price_chg_pct:+.2f}%)"

        st.markdown("### 📌 시장 핵심 요약")
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("선택 종목/자산", selected_name.split(' - ')[0].split(' (')[0])
        m2.metric("현재 시세", f"{formatted_close} {currency_symbol}", delta=delta_str)

        high_val, low_val = display_df['High'].max(), display_df['Low'].min()
        drop_from_high = ((latest_close - high_val) / high_val) * 100
        cummax = display_df['Close'].cummax()
        mdd = ((display_df['Close'] - cummax) / cummax).min() * 100

        m3.metric("기간 최고 · 고점 대비", f"{high_val:,.0f}" if integer_price else f"{high_val:,.2f}", f"{drop_from_high:+.1f}%")
        m3.caption("기간 최저: " + (f"{low_val:,.0f}" if integer_price else f"{low_val:,.2f}") + " " + currency_symbol)
        m4.metric("기간 내 MDD (최대 낙폭)", f"{mdd:.2f}%", delta_color="inverse")

        st.markdown("---")
        tab_titles = [
            "📊 인터랙티브 종합 차트", 
            "📈 벤치마크 상대 수익률(%) 비교", 
            "🔥 맞춤 조건 수급 폭발 스캐너",
            "🧊 장기 초소외주 탐색기",
            "🏢 펀더멘털 & 실적-주가 복합 차트 (TrendSpider)"
        ]
        active_tab = st.radio("탭 선택", tab_titles, horizontal=True, label_visibility="collapsed", key="tab_selector")

        if active_tab == "📊 인터랙티브 종합 차트":
            fig = build_price_chart(display_df, show_ma, show_bb, show_rsi, show_macd)
            st.plotly_chart(fig, width="stretch")

        elif active_tab == "📈 벤치마크 상대 수익률(%) 비교":
            comp_targets = {"S&P 500 지수": "US500", "나스닥 종합지수": "IXIC", "KOSPI 지수": "KS11", "Gold": "GC=F", "비트코인": "BTC/USD"}
            sel_comp = st.selectbox("비교 대상 선택", list(comp_targets.keys()))
            comp_df = load_and_calculate_data(comp_targets[sel_comp], timeframe, selected_period)
            if not comp_df.empty:
                comparison = relative_returns(display_df['Close'], comp_df['Close'])
                if comparison.empty:
                    st.info('비교할 공통 거래일이 없습니다.')
                    st.stop()
                b_main, b_comp = comparison['기준 종목'], comparison['비교 대상']
                c_fig = go.Figure()
                c_fig.add_trace(go.Scatter(x=b_main.index, y=b_main, mode='lines', name=f"기준 종목", line=dict(color='#29B6F6', width=2)))
                c_fig.add_trace(go.Scatter(x=b_comp.index, y=b_comp, mode='lines', name=sel_comp, line=dict(color='#FFB74D', width=2, dash='dot')))
                c_fig.update_layout(height=480, template="plotly_dark", paper_bgcolor="#0E1117", plot_bgcolor="#0E1117", yaxis_title="수익률(%)", hovermode='x unified')
                st.plotly_chart(c_fig, width="stretch")
            else:
                st.warning('비교 대상 시세를 불러오지 못했습니다. 잠시 후 다시 시도해 주세요.')

        elif active_tab == "🔥 맞춤 조건 수급 폭발 스캐너":
            st.markdown("### 🔥 맞춤 조건 수급 폭발 주도주 실시간 스캐너")
            c1, c2, c3, c4 = st.columns([1.2, 1.2, 1.0, 1.0])
            i_lookback = c1.number_input("📅 잠복 거래일수", 1, 365, 20, 5)
            i_threshold = c2.number_input("💰 돌파 거래대금 (억원)", 10, 10000, 500, 50)
            i_min_chg = c3.selectbox("📈 최소 당일 상승률", [0.0, 3.0, 5.0, 7.0, 10.0, 15.0], 0, format_func=lambda x: "전체" if x == 0.0 else f"+{x:.0f}% 이상")
            c4.markdown("<div style='height: 28px;'></div>", unsafe_allow_html=True)
            if c4.button("🔍 조건 검색 실행", type="primary", width="stretch"):
                with st.spinner("KRX (KOSPI/KOSDAQ) 전 종목 스캔 중..."):
                    st.session_state["scan_results_df"], st.session_state["scan_results_date"] = scan_custom_volume_surge(i_lookback, i_threshold * 100_000_000, i_min_chg)
                    st.session_state["last_scanned_params"] = {"lookback": i_lookback, "threshold": i_threshold}

            if st.session_state["scan_results_df"] is not None:
                s_df, s_date = st.session_state["scan_results_df"], st.session_state["scan_results_date"]
                if not s_df.empty:
                    st.success(f"포착 종목 **{len(s_df)}개**")
                    if st.button("📲 텔레그램 전체 전송"):
                        sent = True
                        for idx_s in range(0, len(s_df), 20):
                            chunk = s_df.iloc[idx_s:idx_s+20]
                            lines = [f"🚨 *[수급 폭발 종목]* ({idx_s+1}~{min(idx_s+20, len(s_df))})"]
                            for _, r in chunk.iterrows(): lines.append(f"• *{r['Name']}* (`{r['Code']}`): {r['Close']:,.0f}원 ({r['ChgRate']:+.2f}%) | {r['당일거래대금(억원)']}억")
                            sent = send_telegram_message("\n".join(lines)) and sent
                            time.sleep(0.3)
                        if sent:
                            st.toast("텔레그램 전송 완료!", icon="🚀")
                        else:
                            st.error("전송하지 못한 메시지가 있습니다. 텔레그램 연결 설정과 네트워크를 확인해 주세요.")
                    st.caption(f'스캔 기준일: {s_date}. 거래대금 미제공 시 종가 × 거래량으로 추정합니다.')
                    st.dataframe(s_df.style.format({'Close': '{:,.0f}원', 'ChgRate': '{:+.2f}%', '당일거래대금(억원)': '{:,.1f} 억'}), width="stretch")
                else:
                    st.info('선택 조건에 맞는 종목이 없습니다.')

        elif active_tab == "🧊 장기 초소외주 탐색기":
            st.markdown("### 🧊 장기 초소외주 탐색기 (KOSPI/KOSDAQ)")
            st.caption('시가총액 조건에 맞는 상위 150개 종목을 검사합니다. 선택한 거래일수의 전체 이력이 있는 종목만 포함하며 거래대금이 없으면 종가 × 거래량으로 추정합니다.')
            d1, d2, d3, d4, d5 = st.columns([1.1, 1.1, 1.0, 1.0, 1.0])
            dl = d1.number_input("📅 추적 기간 (거래일수)", 30, 500, 365, 30)
            dm = d2.number_input("🚫 최대 거래대금 상한선 (억원)", 1, 500, 100, 10)
            dmin = d3.number_input("💵 최소 시총 (억원)", 50, 5000, 300, 50)
            dmax = d4.number_input("💎 최대 시총 (억원)", 100, 50000, 3000, 500)
            d5.markdown("<div style='height: 28px;'></div>", unsafe_allow_html=True)
            if d5.button("🧊 소외주 스캔", type="primary", width="stretch"):
                if dmin > dmax:
                    st.error('최소 시가총액은 최대 시가총액 이하로 입력해 주세요.')
                    st.stop()
                with st.spinner('KOSPI / KOSDAQ 초소외주 분석 중...'):
                    st.session_state["dormant_scan_results"], st.session_state["dormant_scan_date"] = scan_dormant_stocks(dl, dm * 100_000_000, dmin, dmax)
                    st.session_state["dormant_params"] = {"lookback": dl, "max_amt": dm}

            if st.session_state["dormant_scan_results"] is not None:
                dd_df = st.session_state["dormant_scan_results"]
                if not dd_df.empty:
                    st.success(f"발굴 종목 **{len(dd_df)}개**")
                    if st.button("📲 소외주 전체 텔레그램 전송"):
                        sent = True
                        for idx_d in range(0, len(dd_df), 20):
                            chunk = dd_df.iloc[idx_d:idx_d+20]
                            lines = [f"🧊 *[초소외주 목록]* ({idx_d+1}~{min(idx_d+20, len(dd_df))})"]
                            for _, r in chunk.iterrows(): lines.append(f"• *{r['Name']}* (`{r['Code']}`): {r['Close']:,.0f}원 | 일평균: {r.get(f'{dl}일평균거래대금(억원)', 0)}억")
                            sent = send_telegram_message("\n".join(lines)) and sent
                            time.sleep(0.3)
                        if sent:
                            st.toast("텔레그램 전송 완료!", icon="🚀")
                        else:
                            st.error("전송하지 못한 메시지가 있습니다. 텔레그램 연결 설정과 네트워크를 확인해 주세요.")
                    st.dataframe(dd_df, width="stretch")
                else:
                    st.info('선택 조건에 맞는 종목이 없습니다.')

        else:
            # ==================== 🏢 5번째 탭: TrendSpider 펀더멘털 복합 차트 (조회 기간 100% 동기화) ====================
            is_korean = str(selected_code).isdigit() and len(str(selected_code)) == 6
            if input_mode == "목록에서 선택" and category not in ("국내주식 (KRX)", "해외주식 (US Custom)"):
                st.info("분기 실적은 기업 주식에서 제공됩니다. 종합 차트에서 선택한 자산의 시세를 확인하세요.")
                st.stop()
            source_lbl = "분기 실적 제공처"
            unit_label = "억원" if is_korean else "Billion USD"

            st.markdown(f"### 🏢 {selected_name} - 펀더멘털 & 분기 실적(KPI) 오버레이 차트")
            st.caption(f"차트 주기: {timeframe} | 선택 기간: {selected_period} | 제공처에 따라 조회 가능한 실적 기간이 다릅니다.")

            with st.spinner(f"{source_lbl}에서 분기 실적 수집 및 기간 동기화 중..."):
                raw_fin_df = load_global_full_history_financials(selected_code)
            source_lbl = raw_fin_df.attrs.get('source', '분기 실적 제공처')
            st.caption('실적은 분기 종료일 기준이며 실제 공시일과 다릅니다. 해당 시점에 알려진 정보만을 보여주는 차트는 아닙니다.')
            if is_korean and not get_setting('DART_API_KEY'):
                st.info('DART 연결 설정이 없어 네이버 금융의 발표된 분기 실적을 조회합니다.')
            elif not is_korean and not get_setting('SEC_USER_AGENT'):
                st.info('SEC 연결 설정이 없어 Yahoo Finance의 분기 실적을 조회합니다.')

            if raw_fin_df.empty:
                st.warning(f"'{selected_name}'의 분기 실적 데이터를 가져올 수 없습니다. 종목 티커를 확인하세요.")
            else:
                synced_price_df = display_df
                c_min, c_max = synced_price_df.index.min(), synced_price_df.index.max()

                # 🎯 조회 기간 범위 내로 실적 데이터 완벽 필터링
                q_fin_df = raw_fin_df.loc[(raw_fin_df.index >= (c_min - datetime.timedelta(days=120))) & (raw_fin_df.index <= c_max)].copy()
                if q_fin_df.empty:
                    st.info('선택한 기간에 표시할 분기 실적이 없습니다. 조회 기간을 늘려 주세요.')
                    st.stop()

                st.markdown(f"#### 📈 주가 & 분기 실적 스텝 오버레이 (현재 기간: `{selected_period}` | 출처: `{source_lbl}`)")
                fig_ts = make_subplots(specs=[[{"secondary_y": True}]])
                fig_ts.add_trace(go.Scatter(x=synced_price_df.index, y=synced_price_df['Close'], mode='lines', name=f'주가 ({timeframe})', line=dict(color='#29B6F6', width=2), fill='tozeroy', fillcolor='rgba(41, 182, 246, 0.04)'), secondary_y=False)

                step_x, step_rev, step_net = [], [], []

                for i in range(len(q_fin_df)):
                    curr_dt = q_fin_df.index[i]
                    next_dt = q_fin_df.index[i+1] if (i+1 < len(q_fin_df)) else curr_dt + datetime.timedelta(days=90)
                    
                    eff_start = max(curr_dt, c_min)
                    eff_end = min(next_dt, c_max)
                    
                    if eff_end >= eff_start:
                        r_val = q_fin_df['Revenue_Eok'].iloc[i] if 'Revenue_Eok' in q_fin_df.columns else np.nan
                        n_val = q_fin_df['NetIncome_Eok'].iloc[i] if 'NetIncome_Eok' in q_fin_df.columns else np.nan
                        step_x.extend([eff_start, eff_end])
                        step_rev.extend([r_val, r_val])
                        step_net.extend([n_val, n_val])

                if 'Revenue_Eok' in q_fin_df.columns and len(step_x) > 0:
                    fig_ts.add_trace(go.Scatter(x=step_x, y=step_rev, mode='lines', name=f'분기 매출액 ({unit_label})', line=dict(color='#26A69A', width=2.8)), secondary_y=True)
                    
                    # 배지 라벨 (HTML 기반 안전 렌더링)
                    b_x, b_y, b_txt = [], [], []
                    for idx_dt, row_data in q_fin_df.iterrows():
                        mid_dt = idx_dt + datetime.timedelta(days=45)
                        if c_min <= mid_dt <= (c_max + datetime.timedelta(days=45)):
                            q_name = f"Q{(idx_dt.month-1)//3+1}'{str(idx_dt.year)[-2:]}"
                            yoy_val = row_data.get('Rev_YoY', np.nan)
                            b_x.append(mid_dt)
                            b_y.append(row_data['Revenue_Eok'])
                            sign = "+" if yoy_val > 0 else ""
                            color_tag = "#26A69A" if (pd.notna(yoy_val) and yoy_val >= 0) else "#EF5350"
                            
                            if pd.notna(yoy_val):
                                b_txt.append(f"<span style='color:{color_tag}; font-weight:bold;'>{q_name}</span><br><span style='color:{color_tag};'>{sign}{yoy_val:.1f}%</span>")
                            else:
                                b_txt.append(f"<b>{q_name}</b><br>{row_data['Revenue_Eok']:,.1f}")

                    if b_x:
                        fig_ts.add_trace(go.Scatter(x=b_x, y=b_y, mode='text', text=b_txt, textposition="top center", showlegend=False), secondary_y=True)

                if 'NetIncome_Eok' in q_fin_df.columns and len(step_x) > 0:
                    fig_ts.add_trace(go.Scatter(x=step_x, y=step_net, mode='lines', name=f'분기 순이익 ({unit_label})', line=dict(color='#FFB74D', width=2, dash='dot')), secondary_y=True)

                fig_ts.update_layout(height=580, template="plotly_dark", paper_bgcolor="#0E1117", plot_bgcolor="#0E1117", hovermode='x unified', margin=dict(l=10, r=10, t=30, b=10), legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1))
                fig_ts.update_yaxes(title_text=f"주가 ({currency_symbol})", secondary_y=False, showgrid=True, gridcolor="#2A2E39")
                fig_ts.update_yaxes(title_text=f"실적 ({unit_label})", secondary_y=True, showgrid=False)
                st.plotly_chart(fig_ts, width="stretch")

                st.markdown("---")
                
                # 하단 차트
                st.markdown(f"#### 📊 선택 기간({selected_period}) 분기 실적 세부 지표 & 마진율 (Segments & KPIs)")
                kpi1, kpi2 = st.columns(2)
                q_labels = [f"{d.year}-Q{(d.month-1)//3+1}" for d in q_fin_df.index]

                with kpi1:
                    fig_k1 = go.Figure()
                    if 'Revenue_Eok' in q_fin_df.columns: fig_k1.add_trace(go.Bar(x=q_labels, y=q_fin_df['Revenue_Eok'], name=f'매출액', marker_color='#29B6F6'))
                    if 'OperatingIncome_Eok' in q_fin_df.columns: fig_k1.add_trace(go.Bar(x=q_labels, y=q_fin_df['OperatingIncome_Eok'], name=f'영업이익', marker_color='#26A69A'))
                    if 'NetIncome_Eok' in q_fin_df.columns: fig_k1.add_trace(go.Bar(x=q_labels, y=q_fin_df['NetIncome_Eok'], name=f'순이익', marker_color='#FFB74D'))
                    fig_k1.update_layout(title=f"선택 기간({selected_period}) 분기별 매출/영업이익/순이익 ({unit_label})", height=360, barmode='group', template="plotly_dark", paper_bgcolor="#0E1117", plot_bgcolor="#0E1117", margin=dict(l=10, r=10, t=40, b=10))
                    st.plotly_chart(fig_k1, width="stretch")

                with kpi2:
                    fig_k2 = make_subplots(specs=[[{"secondary_y": True}]])
                    if 'Net_Margin' in q_fin_df.columns: fig_k2.add_trace(go.Scatter(x=q_labels, y=q_fin_df['Net_Margin'], mode='lines+markers', name='순이익률(%)', line=dict(color='#AB47BC', width=2.5)), secondary_y=False)
                    if 'Rev_YoY' in q_fin_df.columns:
                        yoy_cols = ['#26A69A' if v >= 0 else '#EF5350' for v in q_fin_df['Rev_YoY'].fillna(0)]
                        fig_k2.add_trace(go.Bar(x=q_labels, y=q_fin_df['Rev_YoY'], name='매출 YoY 성장률(%)', marker_color=yoy_cols, opacity=0.4), secondary_y=True)
                    fig_k2.update_layout(title=f"선택 기간({selected_period}) 순이익률(%) 및 매출 YoY 성장률(%)", height=360, template="plotly_dark", paper_bgcolor="#0E1117", plot_bgcolor="#0E1117", margin=dict(l=10, r=10, t=40, b=10))
                    st.plotly_chart(fig_k2, width="stretch")

                with st.expander(f"📋 선택 기간({selected_period}) 분기 실적 원본 데이터 확인"):
                    disp_t = q_fin_df.copy()
                    disp_t.index = [d.strftime('%Y-%m-%d') for d in disp_t.index]
                    for c_name in disp_t.columns:
                        if c_name in ['Revenue_Eok', 'OperatingIncome_Eok', 'NetIncome_Eok']:
                            disp_t[c_name] = disp_t[c_name].apply(lambda x: f"{x:,.2f}" if pd.notna(x) else "-")
                        elif c_name in ['Net_Margin', 'Rev_YoY', 'Net_YoY']:
                            disp_t[c_name] = disp_t[c_name].apply(lambda x: f"{x:+.1f}%" if pd.notna(x) else "-")
                    st.dataframe(disp_t, width="stretch")

except Exception as e:
    st.error(f"오류가 발생했습니다: {e}")
