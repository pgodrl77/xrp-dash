# XRP 실시간 차트

휴대폰: https://raw.githack.com/pgodrl77/xrp-dash/site/index.html

- 2026-12-20 선박 PC 대시보드(localhost:8765)를 그대로 옮김: app/ = 선박 xrp_alert 폴더의 dash.py 등
- GitHub Actions(site.yml)가 5분마다 app/build.py 로 봉 크기별 data/d_<봉>.json·hl.json 을 만들어 site 브랜치에 올림
- 화면(index.html = dash.html)은 그 파일을 읽고 가격·마지막 봉은 OKX 에서 직접 받음
- 공개 저장소라 알림 주소·잔고·거래 기록·내 포지션은 넣지 않음
