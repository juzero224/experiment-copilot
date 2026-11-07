# Experiment Copilot

A/B 테스트 경험이 부족한 실무자가 통계적으로 타당한 실험을 설계하고 결과를 올바르게 해석하도록 돕는 로컬 실행형 CLI Agent입니다. 바꾸려는 내용을 자기 말로 설명하면, Agent가 필요한 것을 묻고 실험을 그대로 진행할 수 있는 설계서를 만듭니다. 실험이 끝나면 `analyze`가 데이터를 검사하고, 결과가 무엇을 뒷받침하고 무엇은 뒷받침하지 않는지 알려 줍니다.

[English README](README.md) · 요청을 한국어로 쓰면 그 실험의 설계서, 리포트, 대화 기록, 터미널 출력이 모두 한국어로 나옵니다. 도움말과 `sample-size`도 한국어로 보려면 `EXPCOPILOT_LANG=ko`를 설정하세요.

## 동작 방식

- **LLM은 대화, 계산은 Python.** 모델은 요청을 가설로 정리하고 지표를 제안하고 질문합니다. 표본 크기, 검정, 신뢰구간과 모든 판단은 Python 코드가 계산합니다.
- **모든 숫자는 사용자에게서.** 모델은 사용자의 메시지를 그대로 인용할 수 있는 숫자만 기록할 수 있습니다. 추정하거나 지어낸 숫자는 거부됩니다.
- **결정은 사용자가.** 사용자가 확인하기 전에는 설계가 확정되지 않고, 분석은 출시하라고 말하지 않고 의사결정 가이드만 줍니다.
- **판단은 규칙이, AI는 설명만.** 분석은 데이터가 보여 주는 것, 실험을 믿을 수 있는지, 의사결정에 무슨 뜻인지를 나눠서 보여 줍니다. 세 가지 모두 코드의 고정 규칙이 정하고, 선택 사항인 AI 해석은 설명만 하며 판단을 바꾸지 못하고 숫자를 쓰지 않습니다.
- **서비스가 아니라 파일.** 실험마다 폴더 하나에 `spec.json`(설계 데이터), `design.md`(설계서), `conversation.md`(대화 기록), 분석 후 `analysis.json`과 `report.md`가 생깁니다.

## 준비물

- [uv](https://docs.astral.sh/uv/) (필요하면 Python 3.11을 알아서 설치합니다)
- OpenAI API 키: `design` 대화와 `analyze`의 AI 해석(선택)에만 필요합니다. 나머지는 키 없이 동작합니다.

## 설치

```bash
git clone https://github.com/juzero224/experiment-copilot.git
cd experiment-copilot
uv sync
```

명령은 프로젝트 폴더에서 `uv run expcopilot ...`으로 실행합니다.

## 빠른 시작 (API 키 없이)

들어 있는 예제를 분석해 봅니다.

```bash
uv run expcopilot analyze examples/signup/data/improvement.csv --spec examples/signup/spec.json --no-llm --out my-first-report
```

질문 네 개에 `y`로 답한 뒤 `my-first-report/report.md`를 열어 보세요. 이 예제는 요청이 영어라 리포트도 영어로 나옵니다. 다른 시나리오(효과 없음, 표본 부족, 배정 비율 이상, 두 그룹에 모두 속한 사용자, Guardrail 악화)는 [examples/README.md](examples/README.md)에 있습니다.

## 단계별 사용법

### 1. 표본 크기 계산

```bash
uv run expcopilot sample-size --baseline 0.10 --mde-rel 0.10 --daily-users 2000
```

전환율 10%에서 상대 +10%(10% → 11%)를 감지하려면, 하루 신규 사용자 2,000명 기준으로 그룹당 14,749명이 필요합니다. 필요 기간은 15일, 권장 기간은 21일(주 단위)입니다. `--table`로 여러 효과 크기를 비교하고, `--json`으로 기계가 읽을 수 있는 출력을 받을 수 있습니다.

### 2. 대화로 실험 설계

OpenAI API 키를 한 번 설정합니다.

```bash
# macOS / Linux
export OPENAI_API_KEY="sk-..."
```

```powershell
# Windows PowerShell (설정 후 새로 연 터미널부터 적용)
setx OPENAI_API_KEY "sk-..."
```

그다음 실험하고 싶은 것을 아무 언어로나 설명합니다.

```bash
uv run expcopilot design "회원가입 버튼 디자인을 바꾸면 가입 전환율이 오를까?"
```

무엇을 실험해야 할지 아직 몰라도 됩니다. Agent가 단계별로 묻습니다. 결과로 무엇을 결정할지, 각 그룹이 무엇을 받는지, 누가 언제 실험에 들어오는지, 무엇을 단위로 나누는지(사용자, 또는 고객사 등), 결과를 어떤 기간 안에 어떻게 재는지, 현재 수치, 비교를 망칠 수 있는 위험을 차례로 정합니다. 잘 모르겠다고 하면 선택지를 설명하고 하나를 추천합니다. 설계가 완성되면 각 숫자의 근거가 된 사용자 문장과 함께 요약을 보여 주고 확정할지 묻습니다. 예를 들어:

```bash
uv run expcopilot design "클래스 플랫폼에 입점하고 열흘이 지나도 첫 수업을 올리지 않은 공방에 전화를 돌리려고 해. 실험으로 효과를 확인하고 싶어"
```

이런 대화를 실제로 한 번 진행한 기록과 그 결과 설계서가 [examples/studio_call/](examples/studio_call/)에 있습니다(`conversation.md`, `design.md`).

- `/show`로 지금까지의 설계를 보고, `/quit`으로 멈춥니다. draft는 이미 저장되어 있습니다.
- 파일은 변경될 때마다 `experiments/<날짜>-<이름>/`에 저장됩니다. 대화는 같은 폴더의 `conversation.md`에 남고, 내 컴퓨터에만 있으며 입력한 내용이 모두 들어 있습니다.
- 나중에 이어서 진행: `uv run expcopilot design --spec experiments/<폴더>/spec.json`

**모델 고르기.** 기본 모델 `gpt-6-luna`는 빠르고 대화 한 번에 약 1센트지만, 가끔 다른 언어 단어가 섞이거나 질문을 덜 쓰기도 합니다. `gpt-6-sol`은 테스트에서 더 안정적이었고 대화 한 번에 약 10~20센트입니다. 한 번만 쓰려면 `--model gpt-6-sol`, 계속 쓰려면 `EXPCOPILOT_MODEL=gpt-6-sol`로 설정합니다. 어느 쪽이든 숫자는 사용자 문장과 대조해 검사하므로, 모델이 실수해도 지어낸 숫자가 설계에 들어가지 않습니다.

### 3. 설계 검사와 확정

```bash
uv run expcopilot validate experiments/<폴더>/spec.json
uv run expcopilot validate experiments/<폴더>/spec.json --confirm
```

`validate`는 파일을 바꾸지 않고 문제와 재계산한 계획을 보여 줍니다. `--confirm`은 오류가 없는 설계를 확정하고 `spec.json`과 `design.md`를 저장합니다.

### 4. 결과 분석

배정 단위 하나당 1행(사용자, 또는 고객사를 나눴다면 고객사), variant와 설계서의 지표마다 0/1(또는 true/false) 컬럼이 있는 CSV를 준비합니다. ID 컬럼 이름은 기본이 `user_id`이고, 다르면 `--user-col account_id`처럼 지정합니다.

```csv
user_id,variant,signup,had_error
u00001,A,0,0
u00002,B,1,0
```

```bash
uv run expcopilot analyze results.csv --spec experiments/<폴더>/spec.json
```

- 먼저 데이터를 검사합니다. 결측, 설계에 없는 variant, 0/1이 아닌 값, 같은 그룹 안의 중복 사용자, 두 그룹에 모두 속한 사용자가 있으면 분석을 멈춥니다. 추측해서 채우거나 빼지 않으니 원본을 고친 뒤 다시 실행하세요.
- 이어서 데이터로는 알 수 없는 질문 네 개(계획한 기간만큼 운영했는지, 중간에 멈추지 않았는지, 도중에 바뀐 것이 없는지, 지표를 설계대로 집계했는지)를 묻습니다. `y`, `n`, `?`(또는 `예`, `아니요`, `모름`)로 답하며, 답은 사용자 진술로 기록됩니다.
- `analysis.json`과 `report.md`가 spec 옆(또는 `--out`)에 저장됩니다. 리포트에는 결과, 통과한 검사, 확인할 수 없는 항목, 그리고 네 가지 의사결정 가이드(출시 검토 후보, 개선 근거 없음, 출시 비권장, 판단 보류) 중 하나가 나옵니다. 판단 보류일 때도 데이터가 지금까지 어느 쪽을 가리키는지("현재까지의 방향 (결론 아님)")와 판단하려면 무엇이 필요한지를 함께 보여 줍니다.
- `--no-llm`은 AI 해석을 건너뛰고, `--no-input`은 모든 질문을 "모름"으로 기록합니다(이때 판단은 보류). 한국어 Excel이 저장한 CSV(CP949)도 읽습니다.

## API 키 없이 쓰기

설계 대화를 빼면 모두 오프라인으로 동작합니다.

- 계획은 `sample-size`로 합니다.
- `spec.json`을 직접 작성하고([examples/signup/spec.json](examples/signup/spec.json)을 복사해 고치면 됩니다) `validate --confirm`으로 확정합니다.
- `analyze --no-llm`으로 AI 해석만 뺀 전체 분석과 리포트를 받습니다.

## 통계 방법

- **표본 크기:** 비합동 분산을 쓰는 양측 두 비율 z-검정. n_c = (z₁₋α/₂ + z₁₋β)² · [p_c(1−p_c) + p_t(1−p_t)/k] / Δ² (k는 처리군 대 대조군 비율). 기본값은 유의수준 0.05, 검정력 0.80, 50:50 배정이며, MDE는 Primary 지표가 좋아지는 방향으로 적용합니다.
- **기간:** 계획 표본 ÷ 하루 신규 고유 대상 사용자 수를 주 단위로 올리고, 최소 7일입니다. 56일을 넘으면 경고합니다.
- **검정:** 같은 비합동 분산 z-검정, 차이의 Wald 신뢰구간, 상대 개선의 로그 척도 신뢰구간. 한 그룹이라도 전환 수나 비전환 수가 10 미만이면 검정하지 않고, 다른 검정으로 대신하지 않습니다.
- **배정 비율 이상(SRM):** 계획한 배정 비율에 대한 카이제곱 적합도 검정, p < 0.001이면 이상으로 봅니다.
- **의사결정 가이드:** 실험이 완전히 타당하지 않거나(검사 실패, 계획 표본 미달, 질문에 "아니요"나 "모름") Primary를 검정할 수 없으면 판단 보류, Primary나 Guardrail 중 하나라도 유의하게 나빠지면 출시 비권장, Primary가 유의하게 좋아지면 출시 검토 후보, 그 외는 개선 근거 없음입니다.
- **Guardrail**은 다중 비교를 보정하지 않고, "유의하지 않음"이 "안전함"이 아니므로 신뢰구간이 허용하는 최대 악화 폭을 보여 줍니다. Secondary 지표는 탐색용이며 판단에 쓰지 않습니다.
- **검증 방법:** 참조값, statsmodels와의 교차 검증, 1종 오류율·검정력·신뢰구간 포함률을 각 20,000회 시뮬레이션으로 확인합니다.

## v0.1의 한계

- 두 그룹, 배정 단위(사용자, 고객사 등) 하나를 무작위로 나누고 같은 단위로 분석(단위 1개당 1행), 0/1 Primary 지표, 한 번 분석하는 고정 표본, 양측 검정만 지원합니다.
- 지원하지 않는 것: 사용자당 매출 같은 평균 지표, 세션당 클릭 같은 비율 지표, A/B/n 테스트, 순차·베이지안·CUPED 분석, 단측·비열등성 검정, 다중 비교 보정, 세그먼트 분석, 세션 단위 배정, 배정 단위와 분석 단위가 다른 설계(예: 고객사로 나누고 사용자로 분석), 집계형 입력(그룹당 1행), 사전 설계 없는 분석.
- 확인하지 못하는 것(모든 리포트에 표시): 배정이 실제로 무작위였는지, id가 한 사람 또는 한 고객사인지, 그룹·실험 간 간섭, 노출 로깅의 정확성, 봇·내부 트래픽, 일시적 반응과 계절성.
- 실험 기간과 도중 변경 여부는 사용자 진술입니다. CSV에 시각 정보가 없어 확인할 수 없습니다.
- LLM은 OpenAI(Chat Completions의 tool calling)입니다. `OPENAI_BASE_URL`로 OpenAI 호환 서버를 쓸 수도 있지만 지원하지는 않습니다.

## 설정

| 변수 | 용도 |
|---|---|
| `OPENAI_API_KEY` | `design`과 `analyze`의 AI 해석에 필요합니다. OpenAI SDK가 읽습니다. |
| `EXPCOPILOT_MODEL` | 사용할 모델(기본 `gpt-6-luna`). Chat Completions API에서 tool calling을 지원해야 합니다. `design --model`이 한 번 덮어씁니다. |
| `OPENAI_BASE_URL` | OpenAI 호환 엔드포인트. best-effort이며 공식 지원하지 않습니다. |
| `EXPCOPILOT_LANG` | `ko`면 도움말, `sample-size` 출력, spec을 읽기 전 오류가 한국어입니다(기본 영어). 실험에 대한 출력은 이 값과 상관없이 요청 언어를 따릅니다. |

OpenAI API 사용료는 ChatGPT 구독과 별도로 청구됩니다. 설계 대화는 대화와 설계 텍스트만, AI 해석은 설계와 집계 결과(그룹별 수)만 보냅니다. user id와 원시 행은 컴퓨터 밖으로 나가지 않습니다.

## 기여

[CONTRIBUTING.md](CONTRIBUTING.md)를 보세요. 프로젝트 문서는 [docs/PROJECT_OVERVIEW.md](docs/PROJECT_OVERVIEW.md)(목표와 범위)와 [docs/IMPLEMENTATION_PLAN.md](docs/IMPLEMENTATION_PLAN.md)(설계, 규칙, 로드맵)이고, 변경 내역은 [CHANGELOG.md](CHANGELOG.md)에 있습니다.

## 라이선스

[MIT](LICENSE)
