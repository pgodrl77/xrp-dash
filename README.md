# XRP 실시간 차트

휴대폰: https://raw.githack.com/pgodrl77/xrp-dash/<main 커밋>/index.html (시작 화면 → app.html 을 GitHub 원본에서 받음)

- 2026-12-20 선박 PC 대시보드(localhost:8765)를 그대로 옮김: app/ = 선박 xrp_alert 폴더의 dash.py 등
- GitHub Actions(site.yml)가 5분마다 app/build.py 로 봉 크기별 data/d_<봉>.json·hl.json 을 만들어 site 브랜치에 올림
- 화면(index.html = dash.html)은 그 파일을 읽고 가격·마지막 봉은 OKX 에서 직접 받음
- 공개 저장소라 알림 주소·잔고·거래 기록·내 포지션은 넣지 않음
- 2026-12-21 githack 이 branch 파일을 몇 시간씩 묵혀 줌(화면·데이터가 8시간 전 것) → index.html 은 바뀌지 않는 시작 화면, 실제 화면은 app.html(raw.githubusercontent, 최대 5분 캐시), 데이터도 raw.githubusercontent site 브랜치에서 읽고 OKX 최근 100봉으로 메운 뒤 EMA·RSI 를 다시 계산
