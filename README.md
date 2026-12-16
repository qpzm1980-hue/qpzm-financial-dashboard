# 글로벌 종합 금융 대시보드

Streamlit으로 국내·해외 주식, 환율, 원자재, 채권, 암호화폐 시세와 기업 분기 실적을 조회합니다.

[운영 사이트](https://qpzm-financial-dashboard-auwi9vq9hsxeajgklwlht4.streamlit.app/)

## 실행

Python 3.11 이상에서 실행합니다. Windows PowerShell 기준:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m streamlit run app.py --server.address 127.0.0.1
```

브라우저에서 `http://127.0.0.1:8501`을 엽니다. 시세·실적 조회에는 인터넷 연결이 필요합니다.

## 사용

1. 왼쪽에서 자산 카테고리와 종목을 고르거나 티커를 직접 입력합니다.
2. 일봉·주봉·월봉, 조회 기간과 보조지표를 선택합니다. 이동평균선·볼린저 밴드·RSI·MACD를 각각 켜고 끌 수 있습니다.
3. 가운데 메뉴에서 종합 차트, 공통 거래일 기준 수익률 비교, 조건별 스캐너, 분기 실적 차트를 선택합니다.
4. 시세를 다시 가져오려면 **최신 시세 강제 갱신**을 누릅니다. 데이터 제공처 장애나 호출 제한 시 잠시 후 다시 조회하세요.

미국주식 기본 목록은 기존 13개(쿠팡 포함)에 88개(오라클 포함)를 추가한 101개 기업입니다. 2026-12-16 [CompaniesMarketCap](https://companiesmarketcap.com/usa/largest-companies-in-the-usa-by-market-cap/)와 [Stock Analysis](https://stockanalysis.com/list/largest-us-companies/)를 비교해 확정한 고정 목록이며 시총 순위에 따라 자동 갱신되지 않습니다. 목록 안에서는 종목명·티커로 검색하고, 목록 밖 종목은 티커를 직접 입력할 수 있습니다. 신규 상장 종목 등은 제공처에 따라 시세·분기 실적 이력이 짧거나 없을 수 있습니다.

스캐너는 KOSPI/KOSDAQ 보통주를 대상으로 합니다. 소외주 탐색기는 시총 조건에 맞는 상위 150개 종목까지 검사하며 설정값은 **거래일수**입니다. 이력이 부족한 종목은 제외하고, 거래대금이 없으면 종가 × 거래량으로 추정합니다. 결과 전송은 텔레그램 버튼을 누를 때만 실행됩니다.

## 선택 설정

설정 파일이 없어도 시세와 공개 분기 실적을 조회합니다. 필요한 항목은 `.streamlit/secrets.example.toml`을 참고하여 로컬 `.streamlit/secrets.toml` 또는 Streamlit Cloud의 Secrets에 설정합니다. 기존 운영 사이트의 설정은 그대로 사용할 수 있습니다. 실제 비밀번호·인증키는 저장소에 올리지 않습니다.

| 항목 | 용도 |
| --- | --- |
| `APP_PASSWORD` | 설정되어 있으면 접속 비밀번호를 요구합니다. |
| `DART_API_KEY` | 국내 기업의 DART 분기 실적을 조회합니다. 없거나 조회가 실패하면 네이버 기업분석의 발표된 실적을 사용합니다. |
| `SEC_USER_AGENT` | 실제 운영자 연락처를 포함한 SEC 요청 식별자입니다. 없거나 조회가 실패하면 Yahoo Finance의 분기 실적을 사용합니다. |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` | 사용자가 전송 버튼을 누를 때 스캐너 결과를 보냅니다. |

설정 파일의 문법이 잘못되면 오류를 표시하며 비밀번호 검사를 건너뛰지 않습니다. 환경 변수도 지원하며 Streamlit Secrets를 우선합니다.

## 복구 내용과 계산 기준

- 설정 파일 누락에 따른 시작 오류를 해결하고 의존성 버전을 고정했습니다.
- 환율 등 거래량이 없는 시계열도 주봉·월봉으로 처리하며 각 주기에 필요한 이동평균 준비 기간을 확보합니다.
- 개편된 네이버 증권 페이지 대신 현재 기업분석 자료에서 항목명으로 실적을 읽고 추정치·미래 분기를 제외합니다.
- DART의 3개월 금액을 그대로 사용하고 4분기는 같은 연결/별도 기준의 연간 금액에서 9개월 누적액을 차감합니다. 필요한 자료가 없으면 추정하지 않습니다. [DART 전체 재무제표 가이드](https://opendart.fss.or.kr/guide/detail.do?apiGrpCd=DS003&apiId=2019020)
- SEC 정정 보고서를 반영하고 연간·9개월 자료가 있으면 4분기를 계산합니다. [SEC API 안내](https://www.sec.gov/search-filings/edgar-application-programming-interfaces)
- YoY는 전년 동일 분기와 비교합니다. 전년 값이 없거나 0·음수이면 표시하지 않습니다. 전분기 증가율로 대체하지 않습니다.
- 실적 그래프의 날짜는 분기 종료일이며 실제 공시일과 다릅니다. 제공처와 종목에 따라 조회 가능한 기간이 다르며 모든 종목의 2015년 이후 자료를 보장하지 않습니다.

## 검증

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m pip check
```

테스트는 시계열 정규화, 보조지표 표시, 수익률 기준일, DART·SEC 분기 계산, 추정 실적 제외, 설정 오류, 비밀번호 인증, 주요 화면 전환을 검증합니다. 자동 화면 테스트는 외부 응답을 고정한 Streamlit AppTest를 사용합니다. 실제 공개 시세 및 네이버 분기 실적도 별도로 확인합니다. 실제 DART·SEC 인증 설정과 텔레그램 전송은 로컬 자동 테스트에서 사용하지 않습니다.
