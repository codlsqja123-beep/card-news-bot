# 카드뉴스 자동 업로드 봇 (인스타그램)

텔레그램으로 원고(또는 주제)를 보내면 카드뉴스 이미지를 만들어 미리보기로 보내 줍니다.
**[✅ 인스타 업로드]** 버튼을 누르면 인스타그램에 캐러셀로 바로 게시됩니다.

```
텔레그램에 원고/주제 전송
   → 카드 이미지 생성 (1080×1350)
   → 텔레그램 미리보기 + [업로드] [수정] [다시 생성] [취소]
   → 업로드 승인 → 인스타 캐러셀 게시 → 게시물 링크 회신
```

- 각자 **자기 계정·자기 키**로 씁니다. 이 프로젝트에는 아무 키도 들어 있지 않습니다.
- 승인 버튼은 `.env`에 등록한 텔레그램 사용자만 누를 수 있습니다.
- 인스타 토큰(60일짜리)은 봇이 하루 한 번 자동으로 연장합니다.

---

## 준비물

| 항목 | 비용 | 소요 |
|---|---|---|
| Mac 또는 Linux, Python 3.10 이상 | 무료 | |
| 텔레그램 계정 | 무료 | 2분 |
| 인스타그램 **비즈니스 또는 크리에이터** 계정 (공개 계정) | 무료 | 2분 |
| Meta 개발자 계정 + 앱 | 무료 | 15분 |
| Cloudinary 계정 (이미지 공개 URL용) | 무료 플랜 | 3분 |
| Anthropic API 키 (AI 원고 생성, **선택**) | 사용량 과금 | 3분 |

---

## 설치

```bash
cd card-news-bot
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
playwright install chromium
cp .env.example .env
```

이후 단계에서 받는 값을 `.env` 파일에 하나씩 채웁니다.

---

## 1단계 · 텔레그램 봇 만들기

1. 텔레그램에서 **@BotFather** 검색 → `/newbot` → 봇 이름과 아이디(`..._bot`)를 정합니다.
2. 받은 토큰을 `.env`의 `TELEGRAM_BOT_TOKEN=`에 붙여 넣습니다.
3. 터미널에서 `python -m cardbot` 실행 → 텔레그램에서 내 봇에게 `/myid` 를 보냅니다.
4. 답장으로 온 숫자를 `TELEGRAM_ALLOWED_USER_IDS=`에 넣고, 터미널에서 `Ctrl+C`로 봇을 끕니다.
   (승인할 사람이 여럿이면 `123,456` 처럼 쉼표로 구분)

## 2단계 · 인스타그램 연결

1. **인스타 계정을 프로페셔널 계정으로 전환**
   인스타 앱 → 설정 → 계정 유형 및 도구 → 프로페셔널 계정으로 전환 (비즈니스 또는 크리에이터). 계정은 **공개** 상태여야 합니다.
2. **Meta 개발자 앱 만들기**
   [developers.facebook.com](https://developers.facebook.com/apps) → 앱 만들기 → 사용 사례에서 **Instagram API**(인스타그램 메시지·콘텐츠 관리) 선택.
3. **API setup with Instagram login** 메뉴에서
   - "Add account"로 내 인스타 계정을 추가합니다 (앱 역할 > 역할 에서 Instagram 테스터로 추가한 뒤 인스타 앱에서 초대를 수락해야 할 수 있습니다).
   - 계정 옆 **Generate token** → 인스타 로그인 → 나온 토큰을 `.env`의 `IG_ACCESS_TOKEN=`에 넣습니다.
   - 권한에 `instagram_business_basic`, `instagram_business_content_publish`가 포함돼야 합니다.
4. 확인: `python -m cardbot check` → `✅ 인스타 연결: @내계정` 이 나오면 성공.

> 앱 검수(App Review)는 **내가 관리하는 계정에 올릴 때는 필요 없는 것**이 Meta 문서의 원칙입니다(Standard Access).
> 다만 개발 모드 앱에서 실제 게시가 되는지는 계정마다 첫 업로드로 확인해 주세요. 막히면 아래 '문제 해결'을 보세요.

## 3단계 · Cloudinary (이미지 공개 URL)

인스타 API는 이미지 파일을 직접 받지 않고 **공개 URL**에서 내려받습니다. 그래서 이미지를 잠시 올려 둘 곳이 필요합니다.

1. [cloudinary.com](https://cloudinary.com) 무료 가입
2. Dashboard(또는 Settings > API Keys)에서 **Cloud name / API Key / API Secret**을 `.env`에 넣습니다.

## 4단계 · AI 원고 생성 (선택)

주제만 보내도 원고를 쓰게 하려면 [console.anthropic.com](https://console.anthropic.com)에서 API 키를 만들어 `ANTHROPIC_API_KEY=`에 넣습니다.
비워 두면 직접 쓴 원고만 받습니다.

## 5단계 · 브랜드

```
BRAND_NAME=머니노트          # 카드 하단·표지 배지
BRAND_HANDLE=@money_note     # 표지·마지막 장에 표시
BRAND_COLOR=#2B59FF          # 메인 색
```

카드 디자인을 바꾸려면 `cardbot/templates/card.html`을 수정하세요.
`python -m cardbot preview sample.txt` 로 텔레그램·인스타 없이 이미지만 뽑아 볼 수 있습니다 (`data/preview/`).

---

## 실행

```bash
source .venv/bin/activate
python -m cardbot
```

텔레그램에서 봇에게 `/help`를 보내 보세요. 컴퓨터가 켜져 있고 이 창이 열려 있는 동안만 동작합니다.

### 사용법

**원고를 직접 보내기** — `---` 줄로 장을 나눕니다 ([sample.txt](sample.txt) 참고)

```
월급날 꼭 해야 할
돈 관리 루틴 5가지
---
통장 쪼개기
월급 통장 하나에 다 두면
얼마 썼는지 모릅니다.
---
자동이체는 월급 다음 날
저축을 '남으면' 하지 말고 먼저 떼어 두세요.
---
캡션: 인스타 본문에 들어갈 글
태그: 돈관리, 재테크, 가계부
```

- 첫 블록 = 표지 (첫 줄 제목, 다음 줄 부제)
- 본문 장은 1~8장. 마지막 장(저장·팔로우 안내)은 자동으로 붙습니다.

**주제만 보내기** (AI 설정 시) — `연말정산 미리 챙길 것 정리해줘` 처럼 보내거나 기사 본문을 붙여 넣습니다.

**버튼**

| 버튼 | 동작 |
|---|---|
| ✅ 인스타 업로드 | 즉시 게시 → 게시물 링크 회신 |
| ✏️ 수정 | 다음 메시지를 수정 요청으로 받음 (AI) 또는 고친 원고로 교체 |
| 🔁 다시 생성 | 같은 주제로 원고를 새로 씀 (AI) |
| ❌ 취소 | 초안 폐기 |

---

## 제한 사항

- 인스타 API 게시 한도: 24시간 동안 계정당 50~100건 (Meta 문서에 두 숫자가 함께 적혀 있음). 캐러셀은 1건으로 계산.
- 이미지: JPEG, 4:5 비율, 8MB 이하 — 봇이 자동으로 맞춥니다.
- 토큰을 60일 넘게 갱신하지 못하면(봇을 두 달 이상 꺼 두면) 만료됩니다. 2단계 3번에서 새로 발급해 `.env`에 넣고 `data/ig_token.json`을 지우세요.

## 문제 해결

| 증상 | 확인할 것 |
|---|---|
| `Invalid OAuth access token` | 토큰을 다시 발급 → `.env` 교체 → `data/ig_token.json` 삭제 |
| `Application does not have permission` | 앱 권한에 `instagram_business_content_publish`가 있는지, 계정이 앱에 추가됐는지 |
| `Media download has failed` | Cloudinary 값이 맞는지, 이미지 URL이 브라우저에서 열리는지 |
| 봇이 대답을 안 함 | `TELEGRAM_ALLOWED_USER_IDS`에 내 ID가 있는지 (`/myid`) |
| 카드 글꼴이 기본 글꼴로 나옴 | 인터넷 연결 확인 (Pretendard 웹폰트를 CDN에서 불러옴) |

## 폴더 구조

```
cardbot/
  bot.py          텔레그램 검토·승인 흐름
  content.py      원고 파싱 / Claude 원고 생성
  render.py       HTML → JPEG 카드 렌더링 (Playwright)
  templates/card.html   카드 디자인
  instagram.py    인스타 캐러셀 발행, 토큰 갱신
  hosting.py      Cloudinary 업로드
  storage.py      초안 저장 (data/drafts/)
tests/            네트워크 없이 도는 테스트 (pytest)
```
