"""네트워크와 화면에서 분리한 시세·분기 실적 계산."""
import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

FINANCIAL_COLUMNS = ['Revenue_Eok', 'OperatingIncome_Eok', 'NetIncome_Eok']


def normalize_prices(frame):
    if frame is None or frame.empty or 'Close' not in frame.columns:
        return pd.DataFrame()
    data = frame.copy()
    data.index = pd.to_datetime(data.index, errors='coerce')
    if data.index.tz is not None:
        data.index = data.index.tz_localize(None)
    data = data.loc[~data.index.isna()].sort_index()
    data = data.loc[~data.index.duplicated(keep='last')]
    for column in ['Open', 'High', 'Low']:
        if column not in data.columns:
            data[column] = data['Close']
    if 'Volume' not in data.columns:
        data['Volume'] = 0
    for column in ['Open', 'High', 'Low', 'Close', 'Volume']:
        data[column] = pd.to_numeric(data[column], errors='coerce').replace([np.inf, -np.inf], np.nan)
    data['Volume'] = data['Volume'].fillna(0)
    return data.dropna(subset=['Open', 'High', 'Low', 'Close'])


def calculate_price_indicators(frame, timeframe='일봉'):
    data = normalize_prices(frame)
    if data.empty:
        return data
    if timeframe != '일봉':
        frequency = {'주봉': 'W-FRI', '월봉': 'ME'}[timeframe]
        data = data.resample(frequency).agg({'Open': 'first', 'High': 'max', 'Low': 'min', 'Close': 'last', 'Volume': 'sum'})
        data = data.dropna(subset=['Open', 'High', 'Low', 'Close'])
    for period in (20, 50, 100, 200):
        data[f'{period}선'] = data['Close'].rolling(period).mean()
    deviation = data['Close'].rolling(20).std()
    data['BB_Upper'] = data['20선'] + deviation * 2
    data['BB_Lower'] = data['20선'] - deviation * 2
    delta = data['Close'].diff()
    gains = delta.clip(lower=0).rolling(14).mean()
    losses = (-delta.clip(upper=0)).rolling(14).mean()
    data['RSI'] = 100 - 100 / (1 + gains / losses)
    data.loc[(gains == 0) & (losses == 0), 'RSI'] = 50
    data['MACD'] = data['Close'].ewm(span=12, adjust=False).mean() - data['Close'].ewm(span=26, adjust=False).mean()
    data['MACD_Signal'] = data['MACD'].ewm(span=9, adjust=False).mean()
    data['MACD_Hist'] = data['MACD'] - data['MACD_Signal']
    return data


def build_price_chart(data, show_ma=True, show_bb=False, show_rsi=True, show_macd=True):
    titles = ['가격 및 이평선', '거래량'] + (['RSI'] if show_rsi else []) + (['MACD'] if show_macd else [])
    fig = make_subplots(rows=len(titles), cols=1, shared_xaxes=True, vertical_spacing=0.035,
                        row_heights=[0.6] + [0.2] * (len(titles) - 1), subplot_titles=titles)
    fig.add_trace(go.Candlestick(x=data.index, open=data['Open'], high=data['High'], low=data['Low'], close=data['Close'],
                                name='시세', increasing_line_color='#26A69A', decreasing_line_color='#EF5350'), row=1, col=1)
    if show_ma:
        for name, color in {'20선': '#FF9800', '50선': '#AB47BC', '100선': '#29B6F6', '200선': '#B0BEC5'}.items():
            fig.add_trace(go.Scatter(x=data.index, y=data[name], name=name, mode='lines', line=dict(color=color, width=1.2)), row=1, col=1)
    if show_bb:
        for name, label in [('BB_Upper', '볼린저 상단'), ('BB_Lower', '볼린저 하단')]:
            fig.add_trace(go.Scatter(x=data.index, y=data[name], name=label, mode='lines', line=dict(color='#90A4AE', width=1, dash='dot')), row=1, col=1)
    colors = np.where(data['Close'] >= data['Open'], '#26A69A', '#EF5350')
    fig.add_trace(go.Bar(x=data.index, y=data['Volume'], name='거래량', marker_color=colors), row=2, col=1)
    row = 3
    if show_rsi:
        fig.add_trace(go.Scatter(x=data.index, y=data['RSI'], name='RSI', line=dict(color='#AB47BC')), row=row, col=1)
        fig.update_yaxes(range=[0, 100], row=row, col=1)
        for level in (30, 70):
            fig.add_hline(y=level, line_dash='dot', line_color='#607D8B', row=row, col=1)
        row += 1
    if show_macd:
        for name, color in [('MACD', '#29B6F6'), ('MACD_Signal', '#FF7043')]:
            fig.add_trace(go.Scatter(x=data.index, y=data[name], name=name, line=dict(color=color, width=1.3)), row=row, col=1)
        fig.add_trace(go.Bar(x=data.index, y=data['MACD_Hist'], name='MACD 히스토그램', marker_color='#78909C'), row=row, col=1)
    fig.update_layout(height=440 + 150 * (len(titles) - 2), template='plotly_dark', paper_bgcolor='#0E1117',
                      plot_bgcolor='#0E1117', xaxis_rangeslider_visible=False, margin=dict(l=10, r=10, t=30, b=10), hovermode='x unified')
    return fig


def relative_returns(main, benchmark):
    aligned = pd.concat([main.rename('기준 종목'), benchmark.rename('비교 대상')], axis=1, join='inner').dropna()
    if aligned.empty or (aligned.iloc[0] == 0).any():
        return pd.DataFrame()
    return (aligned / aligned.iloc[0] - 1) * 100


def financial_metrics(frame):
    """누락 분기는 채우지 않으며, 전년 동일 분기가 없으면 YoY를 표시하지 않습니다."""
    if frame.empty:
        return frame
    result = frame.sort_index().copy()
    periods = result.index.to_period('Q')
    for column, output in [('Revenue_Eok', 'Rev_YoY'), ('NetIncome_Eok', 'Net_YoY')]:
        if column in result:
            by_quarter = pd.Series(result[column].to_numpy(), index=periods).groupby(level=0).last()
            previous = by_quarter.reindex(periods - 4).to_numpy()
            # 0 또는 적자 기준의 백분율은 오해를 피하도록 계산하지 않습니다.
            previous = np.where(previous > 0, previous, np.nan)
            result[output] = (result[column].to_numpy() / previous - 1) * 100
    if 'Revenue_Eok' in result and 'NetIncome_Eok' in result:
        result['Net_Margin'] = result['NetIncome_Eok'] / result['Revenue_Eok'].replace(0, np.nan) * 100
    return result.replace([np.inf, -np.inf], np.nan)


def parse_dart_report(items, year, quarter, fs_div):
    """전체 재무제표 API의 3개월 금액과 누적 금액을 구분합니다."""
    record = {'year': year, 'q_num': quarter, 'fs_div': fs_div}
    names = {
        'Revenue_Eok': {'수익(매출액)', '매출액', '영업수익', '수익', '매출', '보험수익'},
        'OperatingIncome_Eok': {'영업이익', '영업이익(손실)', '영업손익'},
        'NetIncome_Eok': {'당기순이익', '당기순이익(손실)', '분기순이익', '분기순이익(손실)', '반기순이익', '반기순이익(손실)', '연결당기순이익'},
    }
    for column, aliases in names.items():
        record[column] = np.nan
        record[column + '_cumulative'] = np.nan
        for item in items:
            if item.get('sj_div') not in ('IS', 'CIS') or item.get('currency', 'KRW') != 'KRW':
                continue
            if str(item.get('account_nm', '')).replace(' ', '') not in aliases:
                continue
            amount = pd.to_numeric(str(item.get('thstrm_amount', '')).replace(',', ''), errors='coerce')
            cumulative = pd.to_numeric(str(item.get('thstrm_add_amount', '')).replace(',', ''), errors='coerce')
            if pd.isna(amount) and pd.isna(cumulative):
                continue
            record[column] = amount / 100_000_000 if quarter < 4 else np.nan
            record[column + '_cumulative'] = (amount if quarter in (1, 4) else cumulative) / 100_000_000
            break
    return record


def dart_quarters(records):
    output = {}
    for date, record in records.items():
        row = {column: record.get(column, np.nan) for column in FINANCIAL_COLUMNS}
        if record.get('q_num') == 4:
            previous = records.get(pd.Timestamp(year=record['year'], month=9, day=30), {})
            for column in FINANCIAL_COLUMNS:
                # 연간 금액 / 4 같은 추정은 하지 않고 같은 연결/별도 기준의 9개월 누적분만 차감합니다.
                row[column] = (record.get(column + '_cumulative', np.nan) - previous.get(column + '_cumulative', np.nan)
                               if previous.get('fs_div') == record.get('fs_div') else np.nan)
        output[date] = row
    return financial_metrics(pd.DataFrame.from_dict(output, orient='index').dropna(how='all'))


def sec_quarters(facts):
    tags = {
        'Revenue_Eok': ['RevenueFromContractWithCustomerExcludingAssessedTax', 'SalesRevenueNet', 'Revenues', 'TotalRevenuesAndOtherIncome', 'SalesRevenueGoodsNet'],
        'OperatingIncome_Eok': ['OperatingIncomeLoss'],
        'NetIncome_Eok': ['NetIncomeLoss', 'ProfitLoss', 'NetIncomeLossAvailableToCommonStockholdersBasic'],
    }
    output = {}
    for column, candidates in tags.items():
        for tag in candidates:
            periods = {}
            items = facts.get(tag, {}).get('units', {}).get('USD', [])
            for item in sorted(items, key=lambda value: value.get('filed', '')):
                if item.get('form') not in ('10-Q', '10-K', '10-Q/A', '10-K/A') or not item.get('start') or not item.get('end'):
                    continue
                start, end = pd.to_datetime(item['start']), pd.to_datetime(item['end'])
                value = pd.to_numeric(item.get('val'), errors='coerce')
                if pd.notna(value):
                    periods[(start, end)] = value
            quarters = {}
            for (start, end), value in periods.items():
                duration = (end - start).days
                if 60 <= duration <= 115:
                    quarters[end] = value
                elif 330 <= duration <= 380:
                    nine_months = [(finish, amount) for (begin, finish), amount in periods.items()
                                   if begin == start and 240 <= (finish - begin).days <= 300 and 60 <= (end - finish).days <= 115]
                    if nine_months:
                        quarters[end] = value - max(nine_months, key=lambda item: item[0])[1]
            for end, value in quarters.items():
                # 우선 계정의 값을 유지하고 같은 계정의 정정 값은 최신 제출 순으로 선택합니다.
                output.setdefault(end, {}).setdefault(column, value / 1_000_000_000)
    return financial_metrics(pd.DataFrame.from_dict(output, orient='index').sort_index())
