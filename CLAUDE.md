# Claude Code 작업 안내 (이 저장소)

이 저장소는 텔레그램으로 검토·승인하면 인스타그램·스레드에 카드뉴스를 올리고 네이버 블로그 원고를 만들어 주는 파이썬 봇이다.
사용자는 대부분 개발자가 아니다. 설정을 도울 때는 쉬운 한국어로, 한 번에 한 단계씩 안내한다.

## 사용자가 사진과 설명을 주며 카드뉴스를 만들어 달라고 할 때 (API 키 없이)

Anthropic API 키 없이, 지금 이 대화의 Claude가 직접 문구를 쓰고 텔레그램 승인 대기로 보낸다.

1. 사진을 확인한다. 채팅에 첨부된 사진은 메시지에 적힌 경로(예: `[Image: source: …]`)를 쓰고,
   폴더를 알려 주면 그 폴더의 사진을 쓴다. 사진 순서를 사용자에게 한 줄로 확인한다 (1번 = 표지).
2. 사진을 직접 보고 사용자의 설명을 반영해 원고 JSON을 `data/claude/<날짜시각>.json`에 쓴다.
   ```json
   {"title": "표지 제목(18자 안팎)", "subtitle": "표지 부제", "cover_pos": "bottom",
    "slides": [{"headline": "2번 사진 제목", "body": "2번 사진 설명 1~2문장", "pos": "bottom"}],
    "caption": "인스타 캡션 (첫 줄이 후킹, 3~6줄)", "hashtags": ["태그", "…"]}
   ```
   - `slides` 개수 = 사진 수 - 1. `slides[0]`이 2번 사진에 얹힌다.
   - `pos`는 글을 놓을 위치(`top`/`bottom`). 얼굴·제품 등 주요 피사체를 가리지 않는 쪽을 고른다.
   - 디자인 회사 계정이므로 과장 없이 담백하게. 해시태그는 5~10개, `#` 없이.
3. 먼저 이미지만 만들어 직접 본다. 글이 피사체를 가리거나 넘치면 JSON을 고쳐 다시 만든다.
   ```bash
   .venv/bin/python -m cardbot submit data/claude/<파일>.json 사진1 사진2 ... --preview
   ```
4. 사용자에게 카드 이미지를 보여 주고 "텔레그램으로 보낼까요?"라고 확인한 뒤 보낸다.
   ```bash
   .venv/bin/python -m cardbot submit data/claude/<파일>.json 사진1 사진2 ...
   ```
5. 텔레그램에서 사용자가 [✅ 게시]를 누르면 실행 중인 봇이 인스타·스레드에 올린다.
   봇이 꺼져 있으면 버튼이 동작하지 않으므로 `.venv/bin/python -m cardbot`을 백그라운드로 실행해 둔다.
   수정 요청은 이 대화에서 받아 JSON을 고치고 3번부터 다시 한다.

## 사용자가 키·토큰을 채팅에 붙여 넣었을 때

1. 어떤 값인지 알아본다.
   - `숫자:영문자` (예: `1234567890:AAH…`) → `TELEGRAM_BOT_TOKEN`
   - `IGAA…` 또는 Meta 화면에서 받았다고 한 인스타 토큰 → `IG_ACCESS_TOKEN`
   - `TH…` 또는 스레드용이라고 한 토큰 → `THREADS_ACCESS_TOKEN`
   - `cloudinary://…` 한 줄 → `CLOUDINARY_URL` (세 값으로 자동 분리됨)
   - `sk-ant-…` → `ANTHROPIC_API_KEY`
   - 헷갈리면 사용자에게 무엇인지 묻는다. 추측해서 넣지 않는다.
2. `.env` 파일을 직접 편집하지 말고 다음 명령으로 넣는다. 형식 검사와 연결 확인을 같이 해 준다.
   ```bash
   .venv/bin/python -m cardbot set KEY=값
   ```
3. 명령 출력(✅ 계정 확인 / ⚠️ 인식 실패)을 사용자에게 그대로 알려 준다. 실패하면 `설정가이드.md`의 해당 단계를 짚어 준다.
4. 답변에 키 값을 다시 적지 않는다. 앞 4자리…뒤 4자리처럼 가려서만 말한다.
5. 키를 커밋하거나 `.env`를 git에 추가하거나 외부로 보내지 않는다. `.env`는 `.gitignore`에 들어 있다.

## 스레드 단기 토큰(1시간) → 60일 토큰

사용자가 단기 토큰과 Threads 앱 시크릿을 주면 교환한 뒤 결과 토큰을 `set`으로 넣는다.
```bash
curl -s "https://graph.threads.com/access_token?grant_type=th_exchange_token&client_secret=<시크릿>&access_token=<단기토큰>"
```

## 텔레그램 승인자 ID 등록

사용자에게 "텔레그램에서 내 봇에게 아무 말이나 보내 주세요"라고 한 뒤 다음을 실행한다. 봇을 실행 중이면 먼저 끈다.
```bash
.venv/bin/python -m cardbot telegram-id
```

## 처음 설치

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/playwright install chromium
cp -n .env.example .env
```

## 자주 쓰는 명령

| 명령 | 용도 |
|---|---|
| `.venv/bin/python -m cardbot check` | 키·연결 상태 점검 (아무것도 게시하지 않음) |
| `.venv/bin/python -m cardbot` | 봇 실행 (오래 실행되므로 백그라운드로) |
| `.venv/bin/python -m cardbot preview sample.txt` | 카드 이미지만 만들어 보기 → `data/preview/` |
| `.venv/bin/python -m pytest -q tests` | 테스트 (네트워크 없이 동작) |

- `.env`의 `DRY_RUN=true`면 게시하지 않고 올라갈 내용만 보여 준다. 실제 게시로 바꾸기 전에는 사용자에게 확인한다.
- 인스타·스레드 토큰은 사용자가 Meta 개발자 화면에서 직접 발급해야 한다 (`설정가이드.md` 3·4단계). 대신 로그인하거나 비밀번호를 받지 않는다.
