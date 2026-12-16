# SEMI RADAR 카드뉴스 편집기

공개 홈페이지의 `/admin`에서 편집기를 연다. 편집 화면은 4:5 카드 네 장을 저장하고 한 장씩 1080×1350 PNG로 내보낸다. 저장된 문구와 배치는 D1에, 업로드한 이미지와 내보낸 PNG는 비공개 R2에 보관한다. 웨신반도체 카드 원본은 `card-editor/starter.json`을 사용한다.

공개 앱은 `semiradar-worker`에서 `wrangler d1 execute semiradar-cards --remote --file schema.sql`을 적용하고 이 실습실 Worker로 배포한다. `CARD_ADMIN_PASSWORD`와 `CARD_SERVICE_KEY`는 Wrangler 시크릿으로 등록한다. 실제 비밀번호를 Git에 넣지 않는다.

`source-watch`에는 기존 실습실 앱에 반영한 관리자 연결과 공개 피드 갱신 코드가 있다. 실습실에서는 기존 소스 수집기와 같은 `bash start.sh`로 실행한다. 로컬 로그인은 `work/.card-admin-password`를 읽고, 카드는 로컬 SQLite에 저장한다.
