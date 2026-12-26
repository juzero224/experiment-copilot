# Experiment Copilot

A/B 테스트 경험이 적은 사람도 통계적으로 맞는 실험을 설계하고 결과를 해석할 수 있게 돕는 로컬 CLI입니다. 바꾸려는 것을 말로 설명하면 AI가 필요한 것을 물어 설계서를 만들고, 실험이 끝나면 데이터를 검사해 결과가 무엇을 뒷받침하고 무엇은 뒷받침하지 않는지 알려 줍니다.

- **계산과 판단은 코드가 합니다.** AI는 대화와 설명만 하고, 표본 크기·검정·신뢰구간·판단은 Python 코드가 정합니다.
- **숫자는 사용자 말에서만.** AI는 사용자가 한 말을 그대로 인용할 수 있는 숫자만 설계에 적을 수 있습니다.
- **결정은 사용자가.** 설계 확정과 출시 결정은 사용자가 하고, 분석은 의사결정 가이드만 줍니다.
- **모두 내 컴퓨터의 파일로.** 실험마다 폴더 하나에 설계(`spec.json`, `design.md`), 대화 기록, 리포트가 남습니다. 원시 데이터와 user id는 밖으로 나가지 않습니다.

## 설치

[uv](https://docs.astral.sh/uv/)가 필요합니다.

```bash
git clone https://github.com/juzero224/experiment-copilot.git
cd experiment-copilot
uv sync
```

## AI 연결

계산, 설계 검사, 분석은 AI 없이도 됩니다. 대화로 설계하거나 AI 해석을 받으려면 셋 중 하나를 고르세요.

**1. ChatGPT 요금제로 로그인.** API 키 없이 구독 사용량으로 씁니다.

```bash
uv run expcopilot login    # 브라우저에서 로그인. 해제는 logout
```

로컬 화면의 "ChatGPT로 계속하기" 버튼으로도 됩니다. 로그인하면 API 키가 있어도 요금제를 쓰고, 한도에 닿아도 API 키로 저절로 넘어가지 않습니다. 쓸 수 있는 요금제와 한도는 OpenAI가 정하며 [사용량 화면](https://chatgpt.com/settings/usage)에서 볼 수 있습니다. 로그인 정보는 이 컴퓨터의 `~/.expcopilot/`에만 저장합니다.

**2. Claude Code나 Codex 안에서.** 그쪽 구독으로 대화하고, 계산과 검사는 이 도구가 합니다. 한 번만 등록하세요(`<폴더>`는 이 저장소의 전체 경로).

```bash
claude mcp add --scope user expcopilot -- uv run --directory "<폴더>" expcopilot mcp
codex mcp add expcopilot -- uv run --directory "<폴더>" expcopilot mcp
```

그다음 "회원가입 버튼을 바꾸는 실험을 설계해 줘"처럼 말하면 됩니다. 실험은 로컬 화면과 같은 `experiments/`에 저장되어 화면에서 이어 볼 수 있습니다. 알아 둘 점:

- 이 도구는 사용자의 말을 직접 듣지 못하므로, 그렇게 받은 숫자에는 "AI 도우미가 전한 말"이라고 적습니다. **확정할 때 숫자와 인용이 내가 한 말이 맞는지 꼭 확인하세요.**
- 확정은 확인 창이나 터미널(`expcopilot validate ... --confirm`)에서 사용자가 직접 합니다. 확인 창은 말한 숫자마다 인용과 함께 "맞나요?"를 묻습니다. 틀린 값은 체크를 풀면 확정되지 않습니다. AI가 터미널 명령으로 대신 확정하거나 파일을 고치려 하면 허용하지 마세요. 이 도구가 막을 수는 없습니다.
- 결과 분석은 명령이나 로컬 화면에서 합니다. AI에 결과 CSV를 읽게 하면 원시 데이터가 그쪽으로 나갑니다. 분석한 뒤에는 리포트(집계 수치)를 설명해 달라고 할 수 있습니다.

**3. OpenAI API 키.** 쓴 만큼 내며 ChatGPT 구독과 별도입니다. `export OPENAI_API_KEY="sk-..."`(Windows는 `setx OPENAI_API_KEY "sk-..."` 후 새 터미널)로 설정합니다.

## 빠른 시작 (AI 없이)

```bash
uv run expcopilot analyze examples/signup/data/improvement.csv --spec examples/signup/spec.json --no-llm --out my-first-report
```

질문 네 개에 `y`로 답하고 `my-first-report/report.html`을 브라우저로 여세요. 설계부터 리포트까지 한국어로 된 예제는 `examples/trial_ko/`에, 다른 시나리오는 [examples/README.md](examples/README.md)에 있습니다.

## 사용법

```bash
# 1. 표본 크기와 기간
uv run expcopilot sample-size --baseline 0.10 --mde-rel 0.10 --daily-users 2000

# 2. 대화로 설계 (AI 연결 필요)
uv run expcopilot design "회원가입 버튼 디자인을 바꾸면 가입 전환율이 오를까?"

# 3. 설계 검사와 확정
uv run expcopilot validate experiments/<폴더>/spec.json --confirm

# 4. 결과 분석
uv run expcopilot analyze results.csv --spec experiments/<폴더>/spec.json
```

- 설계 대화는 정할 것을 선택지로 묻습니다. 선택지마다 무엇인지, 좋은 점, 아쉬운 점과 추천이 붙습니다. 번호(예: `1 4`)로 고르거나 직접 쓰면 됩니다. 현재 전환율 같은 사실은 짐작하지 않고 묻습니다.
- 어떤 방법으로 시험할지 모르거나 생각한 방법이 맞는지 물으면, 상황을 먼저 묻고 방법 두세 가지를 견줘 줍니다. 방법마다 무엇을 측정하는지와 추천이 붙습니다. 전후 비교처럼 이 도구가 설계하지 않는 방법은 한계만 알려 줍니다.
- 설계는 `experiments/<날짜>-<이름>/`에 저장됩니다. `design --spec experiments/<폴더>/spec.json`으로 이어 가면 AI가 이전 대화를 기억합니다.
- 설계서는 마크다운(`design.md`)입니다. 인쇄하거나 나눠 볼 HTML이 필요하면 로컬 화면의 설계서 보기에서 "HTML 받기"를 누르거나 `uv run expcopilot validate experiments/<폴더>/spec.json --html`을 실행합니다. 열어서 인쇄 버튼을 누르면 되고, 인쇄 창에서 PDF로 저장할 수도 있습니다.
- 결과 CSV는 배정 단위 하나당 한 행(`user_id`, `variant`, 지표마다 0/1 또는 숫자)이고, 그룹별 합계도 됩니다. 필요한 열은 `design.md`의 "결과 데이터 준비"에 적혀 있습니다. 배정 날짜 열 `assigned_at`을 넣으면 실험 기간을 질문 대신 데이터로 확인합니다.
- 그 밖의 명령: `baseline`(과거 데이터로 기준값 계산), `fetch`(실험 폴더의 SQL을 DB에서 실행). 옵션은 `uv run expcopilot --help`로 봅니다.

## 브라우저 화면

```bash
uv run expcopilot ui
```

`http://127.0.0.1:8765/`에서 열립니다(내 컴퓨터에서만). 새 실험 대화, 이어 가기, 결과 분석, 리포트 보기를 브라우저에서 합니다. 실험마다 지난 대화를 말풍선으로 다시 볼 수 있고, 대화 여러 개를 함께 진행할 수 있습니다.

## 통계 가정과 한계

- **지원:** 무작위로 나눈 대조군 하나와 처리군 1~4개, 배정 단위 그대로 분석, 한 번 보는 고정 표본, 양측 검정. 지표는 0/1 비율, 단위별 평균(Welch t-검정), 비율 지표(delta method).
- **판단:** 검사 실패, 계획 표본 미달, 배정 기간 부족(날짜가 있을 때), 확인 질문에 "아니요"나 "모름"이 있으면 판단 보류입니다. Primary나 Guardrail이 유의하게 나빠지면 출시 비권장입니다(Guardrail의 허용 한도 안으로 확인된 악화는 제외). 허용 한도를 정한 Guardrail이 한도 안인지 확인하지 못해도 판단 보류입니다. 유의하지 않은 결과를 "효과 없음"이나 "안전함"으로 말하지 않습니다.
- **처리군이 여럿이면** Primary를 Bonferroni로 보정합니다. **세그먼트** 결과는 탐색용으로만 보여 주고 판단에 쓰지 않습니다.
- **지원하지 않음:** 순차·베이지안·CUPED 분석, 단측 검정, 처리군끼리의 비교, 세션 단위 배정, 사전 설계 없는 분석.
- **확인할 수 없는 것**(리포트에 늘 표시): 배정이 실제로 무작위였는지, 노출 로깅의 정확성, 봇·내부 트래픽, 그룹 간 간섭, 계절성.

## 설정

| 변수 | 용도 |
|---|---|
| `OPENAI_API_KEY` | 대화 설계와 AI 해석 (ChatGPT로 로그인하지 않았을 때) |
| `EXPCOPILOT_MODEL` | 사용할 모델 (기본 `gpt-6-luna`) |
| `EXPCOPILOT_LANG` | `ko`면 도움말과 화면 문구가 한국어. 실험 내용은 요청 언어를 따릅니다 |
| `EXPCOPILOT_DB_URL` | `fetch`가 접속할 DB의 SQLAlchemy URL |

AI에는 대화·설계 텍스트와 집계 결과만 보냅니다. ChatGPT 요금제로 보낸 내용이 모델 학습에 쓰이는지는 OpenAI 문서에서 확인하지 못했습니다. 민감한 내용이라면 ChatGPT의 데이터 설정을 먼저 확인하세요.

## 더 보기

- [examples/README.md](examples/README.md): 시나리오별 예제
- [docs/PROJECT_OVERVIEW.md](docs/PROJECT_OVERVIEW.md): 목표와 범위
- [docs/IMPLEMENTATION_PLAN.md](docs/IMPLEMENTATION_PLAN.md): 설계, 통계 명세, 로드맵
- [CONTRIBUTING.md](CONTRIBUTING.md), [CHANGELOG.md](CHANGELOG.md), 라이선스 [MIT](LICENSE)
