# MBTI Book Talk 운영 가이드

사이트를 운영하면서 알아야 할 것들을 정리한 문서입니다. (2026-11-20 기준)

> 이 저장소는 공개되어 있으므로 비밀번호·토큰 같은 비밀 값은 이 문서에 적지 않습니다.

---

## 1. 주요 주소

| 용도 | 주소 |
|---|---|
| 사이트 (학생·사용자용) | https://dongle0516-mbtibooktalk.hf.space |
| 관리자 페이지 | https://dongle0516-mbtibooktalk.hf.space/admin.html |
| HF Space 설정 (시크릿·재시작·로그) | https://huggingface.co/spaces/dongle0516/mbtibooktalk/settings |
| 데이터 원본 백업 (비공개) | https://huggingface.co/datasets/dongle0516/mbtibooktalk-data |
| 데이터 사본 (GitHub `data` 브랜치, 공개) | https://github.com/marvinloveyou12-rgb/mbtibooktalk/tree/data |
| 코드 (GitHub `main` 브랜치) | https://github.com/marvinloveyou12-rgb/mbtibooktalk |
| 저장 상태 확인 | https://dongle0516-mbtibooktalk.hf.space/api/community/status |

---

## 2. 관리자 페이지

- **들어가는 법**: 사이트 상단 **MBTI Book Talk 로고를 3초 안에 5번** 누르거나, 관리자 페이지 주소로 바로 접속
- **할 수 있는 일**: 추천 도서·후기 목록 보기, 검색·유형별 필터, **삭제**(삭제 → 정말 삭제 두 번 눌러야 실행)
- **검색 통계**(📊 탭): 기간(오늘·7일·30일·90일·전체)과 기능별로 골라 봅니다.
  - 날짜별 이용량, 주제별 분류(검색어·도서명을 자동 분류), 기능별·MBTI 유형별·어린이 연령별 횟수, 시간대별
  - 많이 검색된 검색어(결과 0건 횟수 포함), 많이 조회된 책, 최근 기록 100건
  - **CSV 내려받기**: 고른 기간·기능의 원본 기록을 엑셀에서 열 수 있는 파일로
  - 모으는 것: AI 사서 질문, AI 맞춤 추천 요청, 어린이 AI 길잡이 질문, 어린이 도서 검색·필터, 추천 등록용 도서 검색, 유형 방 책 상세·어린이 도서 상세 열기
  - 검색어는 앞 100자만, IP·사용자 키는 저장하지 않습니다. 같은 검색이 20초 안에 반복되면 한 번으로 셉니다.
- **사서 Q&A**(📚 탭): 국립중앙도서관 「사서에게 물어보세요」 Q&A 동기화 상태
  - 검색에 쓰는 Q&A 수, 동기화로 새로 모은 수, 마지막 동기화, 다음 자동 동기화, 최근 10번 기록
  - **지금 동기화**: 새 Q&A만 바로 받아 옵니다. "전부 다시 받기"를 켜면 기존 답변 수정분까지 반영(30분 이상)
  - 정보나루·국중도 키가 **설정됐는지**만 보여 줍니다(키 값은 표시하지 않음)
- **비밀번호 변경**: 관리자 페이지 오른쪽 위 **비밀번호 변경** 버튼 (4자 이상)
- 비밀번호를 10분 안에 5번 틀리면 그 접속은 10분간 차단됩니다.
- 삭제는 되돌리기 버튼이 없지만, 지운 내용 전체가 `log.jsonl`에 남아 있어 복구할 수 있습니다.
- **비밀번호를 잊었을 때**: HF 데이터셋의 `admin.json` 파일을 삭제하고 Space를 재시작하면 HF 시크릿 `ADMIN_PASSWORD` 값으로 돌아갑니다.

---

## 3. 데이터 저장 방식

사용자가 저장한 추천 도서·후기·하트·참가자 기록은 **서버에 저장되어 모두가 함께 보고, 다시 접속해도 남아 있습니다.**

```
사용자 저장 ─▶ 서버 ─┬─(1분 안)─▶ HF 비공개 데이터셋   ← 원본·복원용
                    └─(5분 안)─▶ GitHub data 브랜치  ← 공개 사본
```

| 파일 | 내용 | HF 데이터셋 | GitHub data |
|---|---|---|---|
| `community.json` | 현재 데이터 (추천·후기·하트·참가자) | ✅ | ✅ |
| `log.jsonl` | 모든 저장·삭제 활동 기록 (시간순) | ✅ | ✅ |
| `admin.json` | 관리자 비밀번호(해시) | ✅ | ❌ 올리지 않음 |
| `nl_qa_sync.json` | 동기화로 새로 모은 사서 Q&A + 동기화 기록 (재시작 때 DB에 되살림) | ✅ | ❌ 올리지 않음 |
| `search_stats.json` | 검색·조회 통계 (날짜·주제·기능별 집계 + 최근 3만 건 원본), 5분마다 백업 | ✅ | ❌ 올리지 않음 (검색어는 공개하지 않음) |

- 서버가 재시작·재배포되어도 HF 데이터셋에서 자동 복원됩니다.
- 서버가 비정상 종료되면 **마지막 1분 이내** 저장분은 잃을 수 있습니다. (정상 재배포 때는 직전에 백업)
- 무료 Space는 오래 접속이 없으면 잠듭니다. 다시 깨어날 때 데이터는 그대로이고 첫 접속만 조금 느립니다.
- **GitHub data 브랜치는 공개**입니다. 후기 내용과 익명 사용자 ID가 보입니다. (사이트에서도 원래 모두에게 보이는 내용)
- data 브랜치 파일은 서버가 덮어쓰므로 **직접 수정하지 마세요.**

---

## 4. HF Space 시크릿 (Settings → Variables and secrets)

**API 키 넣는 법** (키는 채팅·코드·GitHub에 절대 넣지 않습니다)
1. https://huggingface.co/spaces/dongle0516/mbtibooktalk/settings → **Variables and secrets**
2. **New secret** (Variable 아님 — Variable은 공개됨) → Name에 아래 표의 이름, Value에 키 → Save
3. Space가 자동 재시작(안 되면 ⋮ → Restart Space) → 관리자 페이지 📚 사서 Q&A 탭에서 "설정됨" 확인
4. 키가 노출됐다면 발급처에서 재발급 후 같은 방법으로 바꿉니다

| 이름 | 용도 | 없으면 |
|---|---|---|
| `YES24_API_KEY` | 도서 검색·표지·책 소개 (YES24 Open API) | 검색·표지가 비어 나옴 |
| `HF_TOKEN` | 데이터를 HF 데이터셋에 백업·복원 | 재시작 때 데이터 유실 위험 |
| `GITHUB_TOKEN` | 데이터를 GitHub data 브랜치에 사본 업로드 | GitHub 사본만 멈춤 (사이트는 정상) |
| `ADMIN_PASSWORD` | 관리자 초기·복구용 비밀번호 | 관리자 페이지 사용 불가 |
| `NL_API_KEY` | 국립중앙도서관 API | 국중도 검색 불가 |
| `DATA4LIB_API_KEY` | 정보나루 API (질문마다 대출 통계를 실시간 조회) | 답변에 대출 통계가 빠짐 |
| `ANTHROPIC_API_KEY` | AI 사서·맞춤 추천 Agent (Claude) | 기존 템플릿 답변·기본 큐레이션으로 동작 |
| `QA_SYNC_HOUR` (변수, 선택) | 사서 Q&A 자동 동기화 시각 (한국 시간, 기본 4) | 새벽 4시 |
| `QA_SYNC_ENABLED=0` (변수, 선택) | 사서 Q&A 자동 동기화 끄기 | 매일 자동 동기화 |
| `SEMANTIC_ENABLED=0` (변수) | 무료 CPU 과부하 방지용 시맨틱 검색 끄기 | 500/503 오류 위험 |

시크릿을 바꾸면 Space가 자동 재시작되고, 1~3분 뒤 반영됩니다.

---

## 5. 토큰·키 만료 대비

| 항목 | 만료되면 생기는 일 | 해결 |
|---|---|---|
| GitHub 토큰 | 코드 push 실패, GitHub data 사본 중단 | 새 fine-grained 토큰(저장소 `mbtibooktalk`, Contents: Read and write) 발급 → ① 로컬 git remote 주소 ② Space 시크릿 `GITHUB_TOKEN` 둘 다 교체 |
| HF 토큰 | 데이터 백업 중단, HF push 실패 | 새 Write 토큰 발급 → Space 시크릿 `HF_TOKEN`·로컬 git remote 교체 |
| YES24 API 키 | 도서 검색·표지 안 나옴 | [예스24 개발자센터](https://developers.yes24.com)에서 재발급 → `YES24_API_KEY` 교체 |

YES24 API 한도: 초당 10회, 하루 20,000회.

---

## 6. 코드 수정·배포

```bash
cd ~/mbtibooktalk
git add .
git commit -m "변경 내용"
git push origin main     # GitHub + HF Space에 한 번에 배포
```

- push 후 HF가 다시 빌드하는 데 **몇 분** 걸립니다.
- 페이지는 매번 새로 확인하도록 설정되어 있지만, 오래된 화면이 보이면 **Cmd+Shift+R**(Windows: Ctrl+Shift+R)로 새로고침하세요.

---

## 7. 문제가 생겼을 때

| 증상 | 먼저 확인할 것 |
|---|---|
| 표지·검색이 안 나옴 | 시크릿 `YES24_API_KEY` 존재 여부 → Space 로그에 `[yes24]` 메시지 |
| 저장한 글이 사라짐 | `/api/community/status`에서 `"remote": true`, `"ready": true`, `last_error` 확인 |
| GitHub data가 갱신 안 됨 | status의 `github.last_error` (대개 토큰 만료) |
| 사이트 500/503 오류 | Space 페이지 Running 배지 → CPU/RAM, Logs → Container 탭 |
| 관리자 로그인 안 됨 | 10분 차단 여부, 비밀번호 분실 시 2번 항목 참고 |

## 8. AI 사서 Agent

`/api/librarian/ask`는 Claude Agent(`server/librarian_agent.py`)가 처리합니다.
Agent는 사서 Q&A 검색, 정보나루 대출 통계, 도서 목록 검색을 도구로 골라 쓰고,
`server/skills/librarian-answer/SKILL.md`의 규칙(『』 표기, [n] 출처 인용, 추측 금지)에 따라 답합니다.

| 환경변수 | 설명 | 기본값 |
|---|---|---|
| `ANTHROPIC_API_KEY` | Claude API 키. 없으면 Agent를 끄고 기존 템플릿 답변 | — |
| `LIBRARIAN_AGENT` | `0`이면 키가 있어도 Agent 끄기 | `1` |
| `LIBRARIAN_MODEL` | 사용할 모델 | `claude-opus-5-5` |
| `LIBRARIAN_EFFORT` | `low` / `medium` / `high` | `medium` |
| `LIBRARIAN_MAX_TURNS` | 질문당 최대 호출 횟수 | `6` |
| `LIBRARIAN_TIMEOUT` | 질문당 시간 상한(초) | `60` |

Agent가 실패하거나 시간을 넘기면 자동으로 기존 템플릿 답변을 돌려주고, 응답의 `agent_fallback`에 원인을 남깁니다.

### 8-1. 답변 속 책 누르기 (도서 그래프 · 의미 검색 · 퍼지 매칭 + 책 안내 Agent)

답변의 『책 제목』을 누르면 책 창이 열립니다.
- `GET /api/librarian/book?title=&author=` — `server/qa_books.py`가 사서 답변 속 도서 목록("제목 / 저자, 출판사, 연도")을 읽어 만든
  **도서 그래프**(같은 답변에 함께 추천·같은 저자), 그 책을 추천한 답변, **하이브리드(벡터+키워드) 검색**으로 찾은 비슷한 Q&A,
  **글자 n-gram 퍼지 매칭**으로 찾은 제목이 비슷한 책을 돌려줍니다. 그래프는 서버 시작과 Q&A 동기화 뒤에 다시 만듭니다(약 5초).
- `POST /api/librarian/book/guide` — 책 안내 Agent(`server/book_guide_agent.py`)가 위 세 가지를 도구로 써서 책 소개·질문과의 관계·
  다음에 읽을 책을 답합니다. 다음 책은 도구 결과에 나온 책만 남깁니다. 키가 없거나 실패하면 그래프로 만든 기본 안내.
  같은 책·질문은 서버 메모리에 300건까지 캐시, IP당 분당 10회까지만 Claude를 부릅니다.

| 환경변수 | 설명 | 기본값 |
|---|---|---|
| `BOOK_GUIDE_AGENT` | `0`이면 책 안내 Agent 끄기 | `1` |
| `BOOK_GUIDE_EFFORT` / `BOOK_GUIDE_MAX_TURNS` / `BOOK_GUIDE_TIMEOUT` | 노력 수준 / 최대 호출 / 시간 상한(초) | `low` / `4` / `45` |

답변 바로 아래에는 **답변 속 추천 도서** 표지 카드(책 정보·관계 / 🏫 우리 학교 도서관 버튼)와 **추천 도서 관계 지도**가 나옵니다.
`POST /api/librarian/answer-graph {books:[{title,author}]}`가 답변 속 책끼리의 관계(같은 저자·다른 사서 답변에도 함께 추천)와
여러 권과 함께 추천된 '함께 읽으면 좋은 책'(최대 8권)을 도서 그래프에서 찾아 줍니다.

### 8-2. 우리 학교 도서관에서 찾기 (독서로)

모든 책 화면(사서 답변 책 창, 유형 방 책 상세, 어린이 책 창, AI 맞춤 추천)에 「🏫 우리 학교 도서관」 버튼이 있습니다.
처음 누르면 지역 + 학교 이름으로 학교를 고르고(`GET /api/school/search` → 독서로 학교 목록, 브라우저가 직접 못 불러 서버가 대신 조회),
고른 학교는 그 사람의 브라우저(localStorage)에만 저장됩니다. 그 뒤로는 독서로 「우리학교 검색」 결과
(`read365.edunet.net/SchoolSearchResult?searchKeyword=책&provCode=&neisCode=&schoolName=`)가 새 창으로 바로 열려
우리 학교 소장 여부·청구기호·대출 가능 여부를 볼 수 있습니다. 독서로 주소 형식이 바뀌면 `index.html`의 `schUrl()`만 고치면 됩니다.
테스트: `python -m pytest server/tests -q` (가짜 클라이언트 사용, API 키 불필요)

## 9. 맞춤 추천 Agent

큐레이션 탭의 "🤖 나에게 맞는 책 찾기"는 `POST /api/recommend`(`server/recommend_agent.py`)가 처리합니다.
Agent는 큐레이션 목록(`js/data.js`), 커뮤니티 추천·하트, 정보나루 대출 통계, 도서 목록을 도구로 살펴보고,
`server/skills/mbti-book-matching/SKILL.md`의 인지 기능 매칭 기준으로 3~5권을 고릅니다.

- 결과는 JSON 형식으로 받고, 도구 결과에 한 번도 나오지 않은 책은 서버가 빼 버립니다(지어낸 책 차단).
- 키가 없거나 실패하면 그 유형의 기본 큐레이션 목록을 돌려줍니다.

| 환경변수 | 설명 | 기본값 |
|---|---|---|
| `AGENT_MODEL` | 두 Agent 공통 기본 모델 | `claude-opus-5-5` |
| `RECOMMEND_AGENT` | `0`이면 맞춤 추천 Agent 끄기 | `1` |
| `RECOMMEND_MODEL` / `RECOMMEND_EFFORT` | 모델 / 생각 깊이 | `AGENT_MODEL` / `medium` |
| `RECOMMEND_MAX_TURNS` / `RECOMMEND_TIMEOUT` | 호출 횟수 / 시간(초) 상한 | `6` / `60` |

## 10. 네컷 프레임 테마·QR 공유

- **프레임 테마**: 인증샷 탭의 "🎨 프레임 꾸미기"에서 파스텔·별밤·크라프트·도트·체크·필름 중에 고릅니다.
  유형 그룹별 추천 테마가 자동으로 골라져 있습니다(NT 별밤, NF 파스텔, SJ 크라프트, SP 도트).
  "내 배경"으로 직접 고른 이미지를 배경으로 쓸 수 있고, "Pinterest에서 배경 찾기"는 유형에 맞는 검색 결과를 새 창으로 엽니다.
  핀터레스트 이미지를 자동으로 불러오지 않는 이유: 공개 이미지 API가 없고 저작권·약관 문제가 있으며,
  다른 사이트 이미지를 캔버스에 그리면 브라우저 보안 때문에 저장·공유가 막힙니다.
- **QR 공유**: "📤 공유하기"를 누르면 이미지를 서버에 24시간 보관하고 QR 코드·링크·메일 버튼을 보여 줍니다.
  휴대폰 카메라로 QR을 찍으면 `/s/<id>` 페이지가 열리고, 거기서 저장·공유할 수 있습니다.
  - 링크를 아는 사람만 볼 수 있고, 24시간 뒤(또는 Space 재시작 때) 사라집니다.
  - JPEG만, 3MB까지, IP당 시간당 20번까지 올릴 수 있습니다.
  - 환경변수: `SHARE_TTL_HOURS`(기본 24), `SHARE_DIR`(기본 시스템 임시 폴더)
