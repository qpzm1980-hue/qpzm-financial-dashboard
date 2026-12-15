"""네이버 금융의 현재 기업분석 화면에서 발표된 분기 실적을 읽습니다."""
import re
from io import StringIO

import pandas as pd
import requests


def parse_naver_quarters(tables, today=None):
    today = pd.Timestamp(today or pd.Timestamp.today()).normalize()
    result = {}
    mapping = {'매출액': 'Revenue_Eok', '영업이익': 'OperatingIncome_Eok', '당기순이익': 'NetIncome_Eok'}
    for table in tables:
        if not any('주요재무정보' in str(column) for column in table.columns):
            continue
        labels = table.iloc[:, 0].astype(str).str.replace(' ', '', regex=False)
        for column in table.columns[1:]:
            label = ' '.join(map(str, column)) if isinstance(column, tuple) else str(column)
            match = re.search(r'(20\d{2})[./-]?(\d{2})', label)
            if not match or re.search(r'\([EP]\)|추정|예상', label, re.I):
                continue
            year, month = map(int, match.groups())
            if month not in (3, 6, 9, 12):
                continue
            date = pd.Timestamp(year=year, month=month, day=1) + pd.offsets.MonthEnd(0)
            if date > today:
                continue
            row = {}
            for name, key in mapping.items():
                values = table.loc[labels.eq(name), column]
                row[key] = pd.to_numeric(str(values.iloc[0]).replace(',', ''), errors='coerce') if len(values) else float('nan')
            if any(pd.notna(value) for value in row.values()):
                result[date] = row
    return result


def fetch_naver_quarters(code):
    headers = {'User-Agent': 'Mozilla/5.0'}
    page_url = 'https://navercomp.wisereport.co.kr/v2/company/c1010001.aspx'
    page = requests.get(page_url, params={'cmp_cd': code}, headers=headers, timeout=8)
    page.raise_for_status()
    match = re.search(r"encparam:\s*'([^']+)'", page.text)
    if not match:
        return {}
    response = requests.get('https://navercomp.wisereport.co.kr/v2/company/ajax/cF1001.aspx',
                            params={'cmp_cd': code, 'fin_typ': '0', 'freq_typ': 'Q', 'encparam': match.group(1)},
                            headers={**headers, 'Referer': page_url}, timeout=8)
    response.raise_for_status()
    tables = pd.read_html(StringIO(response.text), flavor='lxml')
    return parse_naver_quarters(tables)
