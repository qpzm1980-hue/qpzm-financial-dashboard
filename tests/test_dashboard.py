import datetime
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import FinanceDataReader as fdr
import streamlit as st
import requests
import urllib.request
import yfinance as yf
from streamlit.testing.v1 import AppTest

from dashboard_core import (normalize_prices, calculate_price_indicators, build_price_chart,
                            relative_returns, financial_metrics, parse_dart_report, dart_quarters, sec_quarters)
from dashboard_config import get_setting
from financial_sources import parse_naver_quarters

APP = str(Path(__file__).resolve().parents[1] / 'app.py')


@pytest.fixture
def prices():
    index = pd.date_range(end=pd.Timestamp.today().normalize(), periods=7000, freq='D')
    close = np.arange(len(index), dtype=float) + 100
    return pd.DataFrame({'Open': close - 1, 'High': close + 2, 'Low': close - 2, 'Close': close, 'Volume': 100}, index=index)


@pytest.mark.parametrize('timeframe', ['일봉', '주봉', '월봉'])
def test_close_only_assets_support_every_timeframe(timeframe, prices):
    result = calculate_price_indicators(prices[['Close']], timeframe)
    assert not result.empty
    assert result['Volume'].eq(0).all()
    assert result['200선'].notna().any()
    assert set(['Open', 'High', 'Low', 'Close', 'Volume', 'RSI', 'MACD']).issubset(result.columns)


def test_normalize_prices_removes_invalid_dates_and_duplicate_rows():
    raw = pd.DataFrame({'Close': [1, 2, 'bad', 4]}, index=['2026-01-01', '2026-01-01', '2026-01-02', 'invalid'])
    result = normalize_prices(raw)
    assert len(result) == 1
    assert result.iloc[0]['Close'] == 2
    assert len(raw) == 4


def test_indicator_switches_and_flat_market_rsi(prices):
    prices.loc[:, ['Open', 'High', 'Low', 'Close']] = 100
    calculated = calculate_price_indicators(prices)
    assert calculated['RSI'].iloc[-1] == 50
    chart = build_price_chart(calculated.tail(30), show_ma=False, show_bb=True, show_rsi=True, show_macd=False)
    names = {trace.name for trace in chart.data}
    assert {'볼린저 상단', '볼린저 하단', 'RSI'} <= names
    assert not {'20선', 'MACD', 'MACD_Signal'} & names
    chart = build_price_chart(calculated.tail(30), show_bb=False, show_rsi=False, show_macd=True)
    names = {trace.name for trace in chart.data}
    assert {'20선', 'MACD', 'MACD_Signal', 'MACD 히스토그램'} <= names
    assert not {'RSI', '볼린저 상단'} & names


def test_returns_use_common_start_date():
    main = pd.Series([50, 100, 120], index=pd.date_range('2026-01-01', periods=3))
    benchmark = pd.Series([200, 210], index=pd.date_range('2026-01-02', periods=2))
    result = relative_returns(main, benchmark)
    assert result.iloc[0].eq(0).all()
    assert result.iloc[-1]['기준 종목'] == pytest.approx(20)
    assert result.iloc[-1]['비교 대상'] == pytest.approx(5)


def test_yoy_uses_same_quarter_last_year_without_quarterly_fallback():
    data = pd.DataFrame({'Revenue_Eok': [100, 110, 120, 130, 200], 'NetIncome_Eok': [0, 5, 10, 15, 20]},
                        index=pd.to_datetime(['2024-03-31', '2024-06-30', '2024-12-31', '2025-03-31', '2025-09-30']))
    result = financial_metrics(data)
    assert result.loc['2025-03-31', 'Rev_YoY'] == pytest.approx(30)
    assert pd.isna(result.loc['2025-09-30', 'Rev_YoY'])
    assert pd.isna(result.loc['2025-03-31', 'Net_YoY'])
    assert pd.isna(result.iloc[1]['Rev_YoY'])


def dart_item(amount, cumulative=None):
    return {'sj_div': 'IS', 'account_nm': '매출액', 'currency': 'KRW', 'thstrm_amount': str(amount * 100_000_000),
            'thstrm_add_amount': '' if cumulative is None else str(cumulative * 100_000_000)}


def test_dart_three_month_amount_is_not_subtracted_twice():
    reports = {}
    for quarter, date, amount, cumulative in [(1, '03-31', 100, 100), (2, '06-30', 120, 220), (3, '09-30', -10, 210), (4, '12-31', 300, None)]:
        reports[pd.Timestamp('2025-' + date)] = parse_dart_report([dart_item(amount, cumulative)], 2025, quarter, 'CFS')
    result = dart_quarters(reports)
    assert result['Revenue_Eok'].tolist() == [100, 120, -10, 90]
    del reports[pd.Timestamp('2025-09-30')]
    assert pd.Timestamp('2025-12-31') not in dart_quarters(reports).index


def test_dart_excludes_cashflow_and_different_consolidation_basis():
    cashflow = {**dart_item(999), 'sj_div': 'CF'}
    q3 = parse_dart_report([cashflow, dart_item(120, 300)], 2025, 3, 'OFS')
    annual = parse_dart_report([dart_item(500)], 2025, 4, 'CFS')
    result = dart_quarters({pd.Timestamp('2025-09-30'): q3, pd.Timestamp('2025-12-31'): annual})
    assert result['Revenue_Eok'].tolist() == [120]


def test_sec_uses_latest_amendment_and_derives_fourth_quarter():
    facts = {'Revenues': {'units': {'USD': [
        {'start': '2025-01-01', 'end': '2025-03-31', 'filed': '2025-04-20', 'form': '10-Q', 'val': 100e9},
        {'start': '2025-01-01', 'end': '2025-03-31', 'filed': '2025-05-01', 'form': '10-Q/A', 'val': 110e9},
        {'start': '2025-01-01', 'end': '2025-09-30', 'filed': '2025-10-20', 'form': '10-Q', 'val': 600e9},
        {'start': '2025-01-01', 'end': '2025-12-31', 'filed': '2026-02-01', 'form': '10-K', 'val': 900e9},
    ]}}}
    result = sec_quarters(facts)
    assert result.loc['2025-03-31', 'Revenue_Eok'] == 110
    assert result.loc['2025-12-31', 'Revenue_Eok'] == 300
    assert pd.Timestamp('2025-09-30') not in result.index


def test_absent_secrets_use_optional_environment_and_parse_errors_fail_closed(monkeypatch):
    class Missing:
        def get(self, name):
            raise FileNotFoundError('No secrets found. Valid paths: test')
    monkeypatch.setattr(st, 'secrets', Missing())
    monkeypatch.setenv('DASHBOARD_TEST_SETTING', '테스트')
    assert get_setting('DASHBOARD_TEST_SETTING') == '테스트'
    assert get_setting('UNCONFIGURED_TEST_SETTING', '기본') == '기본'
    class Invalid:
        def get(self, name):
            raise FileNotFoundError('Error parsing secrets file')
    monkeypatch.setattr(st, 'secrets', Invalid())
    with pytest.raises(FileNotFoundError):
        get_setting('APP_PASSWORD')


def test_naver_parses_labels_and_excludes_estimates_and_future_quarters():
    columns = pd.MultiIndex.from_tuples([('주요재무정보', '주요재무정보'), ('분기', '2025/09'), ('분기', '2025/12(E)'), ('분기', '2026/03')])
    table = pd.DataFrame([['당기순이익', '-20', '50', '70'], ['매출액', '1,000', '2,000', '3,000'], ['영업이익', '100', '200', '300']], columns=columns)
    result = parse_naver_quarters([table], today='2026-01-01')
    assert list(result) == [pd.Timestamp('2025-09-30')]
    assert result[pd.Timestamp('2025-09-30')] == {'Revenue_Eok': 1000, 'OperatingIncome_Eok': 100, 'NetIncome_Eok': -20}


@pytest.fixture
def dashboard(monkeypatch, prices):
    st.cache_data.clear()
    listing = pd.DataFrame([{'Name': '테스트 기업', 'Code': '005930', 'Market': 'KOSPI', 'Marcap': 1e12, 'Volume': 100, 'Close': 100, 'Amount': 10000}])
    monkeypatch.setattr(fdr, 'StockListing', lambda *args: listing.copy())
    monkeypatch.setattr(fdr, 'DataReader', lambda code, *args: prices[['Close']].copy() if '/' in code else prices.copy())
    def unavailable(*args, **kwargs):
        raise requests.ConnectionError('검증용 연결 실패')
    monkeypatch.setattr(requests, 'get', unavailable)
    class NoFinancials:
        quarterly_financials = pd.DataFrame()
    monkeypatch.setattr(yf, 'Ticker', lambda ticker: NoFinancials())
    app = AppTest.from_file(APP, default_timeout=15)
    app.run()
    return app


def choose(app, label, value):
    next(widget for widget in app.radio if widget.label == label).set_value(value).run()
    assert not app.exception
    assert not app.error


def test_dashboard_starts_without_secrets_and_authentication_still_works(dashboard):
    assert not dashboard.exception
    assert not dashboard.error
    assert len(dashboard.metric) == 4
    assert len(dashboard.get('plotly_chart')) == 1
    protected = AppTest.from_file(APP)
    protected.secrets['APP_PASSWORD'] = '검증용-비밀번호'
    protected.run()
    assert protected.text_input[0].label == '접속 비밀번호'
    assert not protected.get('plotly_chart')
    protected.text_input[0].set_value('틀린 값')
    protected.button[0].click().run()
    assert '불일치' in protected.error[0].value
    protected.text_input[0].set_value('검증용-비밀번호')
    protected.button[0].click().run()
    assert not protected.exception
    assert len(protected.get('plotly_chart')) == 1


def test_forex_weekly_and_monthly_render_without_volume(dashboard):
    choose(dashboard, '🌐 자산 카테고리', '환율 (Forex)')
    for timeframe in ['주봉', '월봉']:
        choose(dashboard, '📊 차트 주기', timeframe)
        assert len(dashboard.get('plotly_chart')) == 1


def test_every_tab_handles_empty_optional_data(dashboard):
    choose(dashboard, '탭 선택', '📈 벤치마크 상대 수익률(%) 비교')
    assert len(dashboard.get('plotly_chart')) == 1
    choose(dashboard, '탭 선택', '🔥 맞춤 조건 수급 폭발 스캐너')
    next(button for button in dashboard.button if button.label == '🔍 조건 검색 실행').click().run()
    assert any('조건에 맞는 종목이 없습니다' in info.value for info in dashboard.info)
    choose(dashboard, '탭 선택', '🧊 장기 초소외주 탐색기')
    next(button for button in dashboard.button if button.label == '🧊 소외주 스캔').click().run()
    assert not dashboard.exception
    choose(dashboard, '탭 선택', '🏢 펀더멘털 & 실적-주가 복합 차트 (TrendSpider)')
    assert any('실적 데이터를 가져올 수 없습니다' in warning.value for warning in dashboard.warning)


def test_empty_ticker_and_non_company_fundamentals_are_explained(dashboard):
    choose(dashboard, '🌐 자산 카테고리', '암호화폐 (Crypto)')
    choose(dashboard, '탭 선택', '🏢 펀더멘털 & 실적-주가 복합 차트 (TrendSpider)')
    assert any('기업 주식' in info.value for info in dashboard.info)
    choose(dashboard, '🔍 종목 선택 방식', '티커 직접 입력')
    next(widget for widget in dashboard.text_input if '티커 직접 입력' in widget.label).set_value('').run()
    assert not dashboard.exception
    assert any('티커를 입력' in info.value for info in dashboard.info)


def test_telegram_failure_is_not_reported_as_success(dashboard, monkeypatch):
    calls = []
    def failed_send(*args, **kwargs):
        calls.append(True)
        raise OSError('검증용 전송 실패')
    monkeypatch.setattr(urllib.request, 'urlopen', failed_send)
    dashboard.secrets['TELEGRAM_BOT_TOKEN'] = '검증용-토큰'
    dashboard.secrets['TELEGRAM_CHAT_ID'] = '검증용-대화방'
    dashboard.session_state['scan_results_df'] = pd.DataFrame([{'Name': '검증 기업', 'Code': '005930', 'Close': 100, 'ChgRate': 5.0, '당일거래대금(억원)': 500.0}])
    choose(dashboard, '탭 선택', '🔥 맞춤 조건 수급 폭발 스캐너')
    next(button for button in dashboard.button if button.label == '📲 텔레그램 전체 전송').click().run()
    assert len(calls) == 1
    assert not dashboard.exception
    assert any('전송하지 못한 메시지' in item.value for item in dashboard.error)
    assert not dashboard.get('toast')
