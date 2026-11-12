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

방문자당 매출처럼 단위마다 숫자 하나인 지표(v0.3)는 전환율 대신 평균과 표준편차를 줍니다.

```bash
uv run expcopilot sample-size --mean 50 --sd 100 --mde-rel 0.10 --daily-users 500
```

표준편차는 대개 모릅니다. 실험 전 기간의 데이터(배정 단위 하나당 한 행)에서 평균, 표준편차, 값의 치우침(왜도)을 계산할 수 있습니다.

```bash
uv run expcopilot baseline last_month.csv --spec experiments/<폴더>/spec.json
```

코드가 파일을 읽어 초안 설계에 출처 "과거 데이터"와 파일 해시와 함께 기록합니다. AI는 이 파일을 보지 않습니다. 로컬 화면의 초안 실험에서도 "과거 데이터로 기준값"으로 할 수 있습니다.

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

- **숫자는 코드가 계산한 그대로 보여 줍니다.** 표본 크기, 기간, 실현 가능성 표는 AI가 옮겨 적지 않고 "코드 계산" 표로 나오며 `conversation.md`에도 남습니다.
- **유입량은 아는 단위로 말하면 됩니다.** 하루·주·월 중 편한 단위로("한 달에 13곳 정도") 말하면 하루 평균은 코드가 계산합니다.
- **기준 비율을 아직 몰라도 됩니다.** 유입량으로 기간별로 확인할 수 있는 가장 작은 변화를 여러 기준 비율에 대해 보여 줍니다. 이 규모로 실험이 답을 줄 수 있는지 먼저 알 수 있습니다. 끝내 알 수 없으면 그럴듯한 값을 골라 가정으로 진행할 수 있고, 설계서에 사용자 가정으로 남으며 나중에 대조군 비율과 비교하라고 알려 줍니다.
- **먼저 알아 와야 할 것이 있으면** AI가 여기서 멈출지 묻고, 코드가 빠진 것과 이어 가는 방법을 정리해 줍니다.
- `design.md` 맨 위의 "이 설계서를 읽는 법"은 부분마다 누가 썼고 무엇으로 확인했는지 보여 줍니다.
- **무엇을 수집할지도 설계에 들어갑니다.** 에이전트가 배정과 지표마다 어디에 기록되는지 묻고, `design.md`의 "결과 데이터 준비"에 실험 전에 준비할 기록, 분석용 CSV의 열과 첫 줄, 합계만 뽑을 때의 형식을 적습니다.
- **Guardrail은 얼마나 나빠져도 되나요? (v0.5)** 에이전트가 Guardrail마다 받아들일 수 있는 최대 악화 폭(허용 한도)을 %p나 지표 단위("오류율이 0.5%p 넘게 늘면 안 된다") 또는 %("매출이 3% 넘게 줄면 안 된다")로 묻고, 지금 수준도 묻습니다. 허용 한도가 있으면 분석이 그 Guardrail이 한도 안에 있었는지(비열등) 확인하고, 출시 검토 후보가 되려면 한도를 정한 Guardrail이 모두 한도 안이어야 합니다. 지금 수준까지 있으면 코드가 그 확인에 필요한 표본도 계산해, Primary와 각 Guardrail에 필요한 표본 중 가장 큰 값을 계획 표본으로 쓰고 `design.md`에 각각 적습니다. 허용 한도는 실험 전에 정하며, 결과를 본 뒤 바꾸지 않습니다. Guardrail의 지금 수준은 과거 데이터 파일에 그 열이 있으면 `expcopilot baseline`이 계산합니다.

- `/show`로 지금까지의 설계를 보고, `/quit`으로 멈춥니다. draft는 이미 저장되어 있습니다.
- 파일은 변경될 때마다 `experiments/<날짜>-<이름>/`에 저장됩니다. 대화는 같은 폴더의 `conversation.md`에 남고(확정을 물을 때 보여 준 설계 화면도 함께), 내 컴퓨터에만 있으며 입력한 내용이 모두 들어 있습니다.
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

합계만 뽑을 수 있다면 변형 하나당 한 행도 됩니다. `users`는 그 그룹에 배정된 수, 지표 열은 그중 1인 수입니다. `users` 열이 있고 ID 열이 없으면 집계형으로 읽고, `--format user`나 `--format aggregated`로 직접 정할 수도 있습니다.

```csv
variant,users,signup,had_error
A,4000,392,46
B,4000,503,33
```

- 먼저 데이터를 검사합니다. 결측, 설계에 없는 variant, 0/1이 아닌 값, 같은 그룹 안의 중복 사용자, 두 그룹에 모두 속한 사용자가 있으면 분석을 멈춥니다. 추측해서 채우거나 빼지 않으니 원본을 고친 뒤 다시 실행하세요.
- 이어서 데이터로는 알 수 없는 질문 네 개(계획한 기간만큼 운영했는지, 중간에 멈추지 않았는지, 도중에 바뀐 것이 없는지, 지표를 설계대로 집계했는지)를 묻습니다. `y`, `n`, `?`(또는 `예`, `아니요`, `모름`)로 답하며, 답은 사용자 진술로 기록됩니다.
- 합계로는 결측, 중복 사용자, 두 그룹에 모두 속한 사용자를 볼 수 없어서 그 검사는 하지 않고, 집계하기 전에 확인했는지 다섯 번째 질문으로 묻습니다.
- `analysis.json`과 `report.md`가 spec 옆(또는 `--out`)에 저장됩니다. 리포트에는 결과, 통과한 검사, 확인할 수 없는 항목, 그리고 네 가지 의사결정 가이드(출시 검토 후보, 개선 근거 없음, 출시 비권장, 판단 보류) 중 하나가 나옵니다. 판단 보류일 때도 데이터가 지금까지 어느 쪽을 가리키는지("현재까지의 방향 (결론 아님)")와 판단하려면 무엇이 필요한지를 함께 보여 줍니다.
- **분석은 모두 남습니다 (v0.5).** 실행할 때마다 `analysis.json`과 `report.md`를 spec 옆 `analyses/<시각>/`에도 남깁니다. 계획 표본이나 권장 기간 전에 결과를 본 기록이 있으면, 일찍 멈췄는지 묻는 질문에 그 횟수가 나오고 리포트의 "분석 이력"에 이전 분석이 정리됩니다. 여러 번 본 결과의 거짓 양성 확률도 보여 줍니다: 처음 유의할 때 멈춘다면 변경에 효과가 없어도 "유의함"이 나올 확률입니다(예: 계획 표본의 61%에서 한 번, 100%에서 한 번 보면 5% 대신 약 8%). 이 기록은 판단을 바꾸지 않고, 판단은 사용자의 답이 정합니다.
- `--no-llm`은 AI 해석을 건너뛰고, `--no-input`은 모든 질문을 "모름"으로 기록합니다(이때 판단은 보류). 한국어 Excel이 저장한 CSV(CP949)도 읽습니다.

### 5. DB에서 데이터 가져오기 (v0.4)

CSV를 직접 뽑는 대신, `expcopilot fetch`가 사용자가 쓴 SQL 파일을 DB에서 실행하고 결과 행을 실험의 `data/` 폴더에 같은 방식의 사본으로 남깁니다. SQLAlchemy 드라이버가 있는 DB라면 어디든 됩니다.

1. 실험 폴더에 쿼리를 씁니다. 확정된 설계는 `queries/results.sql`(실험 결과. 열은 `design.md`의 "결과 데이터 준비"에 적힌 대로), 초안은 `queries/baseline.sql`(과거 데이터. id와 Primary 지표의 열)입니다. 테이블의 열 이름이 다르면 `AS`로 맞추세요.
2. 연결 URL을 설정합니다. 환경 변수에서만 읽고 저장하지 않으며, 보여 줄 때는 비밀번호를 가립니다.

   ```bash
   # macOS / Linux
   export EXPCOPILOT_DB_URL='postgresql+psycopg://analyst:password@db.example.com/shop'
   ```

   ```powershell
   # Windows PowerShell
   $env:EXPCOPILOT_DB_URL = 'postgresql+psycopg://analyst:password@db.example.com/shop'
   ```

3. DB 드라이버와 함께 실행합니다. SQLAlchemy는 `uv sync`로 설치되고, 드라이버는 `--with`로 그 실행에만 더합니다.

   ```bash
   uv run --with "psycopg[binary]" expcopilot fetch --spec experiments/<폴더>/spec.json
   ```

   저장한 행 수와 위치, 다음 명령(결과면 `analyze`, 과거 데이터면 `baseline`)을 출력합니다.

| DB | 드라이버 (`--with`) | URL |
|---|---|---|
| PostgreSQL | `psycopg[binary]` | `postgresql+psycopg://user:password@host:5432/db` |
| MySQL | `pymysql` | `mysql+pymysql://user:password@host/db` |
| Snowflake | `snowflake-sqlalchemy` | `snowflake://user:password@account/db/schema?warehouse=wh` |
| BigQuery | `sqlalchemy-bigquery` | `bigquery://project` |
| Databricks | `databricks-sqlalchemy` | `databricks://token:<token>@<host>?http_path=<path>&catalog=<catalog>&schema=<schema>` |
| SQLite | (내장) | `sqlite:///path/to/file.db` |

URL 옵션은 각 드라이버 문서를 보세요. 비밀번호에 `@`, `:`, `/`가 있으면 퍼센트 인코딩으로 적어야 합니다(`@`는 `%40`).

- 읽기 전용 계정을 쓰세요. 쿼리는 쓴 그대로 실행되고 연결은 커밋 없이 닫지만, DB에 따라 쓰기가 바로 반영될 수 있습니다.
- 사본 이름은 SQL 파일 이름과 내용으로 정해져서(`results-1a2b3c4d.csv`) 다시 가져와도 이전 사본을 덮어쓰지 않습니다. 옆의 `.fetch.json`에 쿼리, 실행 시각, DB(비밀번호 제외), 행 수가 남고, 분석 리포트의 "재현 정보"에 기록됩니다.
- NULL은 빈칸이 되고, 데이터 검사가 결측으로 알립니다. 아무것도 채우지 않습니다.
- 결과는 종료 기준을 채운 뒤 한 번 가져오세요. 확정한 뒤 권장 기간이 지나기 전에 확정된 설계의 결과를 가져오면 peeking 경고를 내고, 그 사본의 분석은 판단 보류가 됩니다(V03). U01에 어떻게 답하든 실험이 아직 그만큼 운영됐을 수 없기 때문입니다.
- 프로젝트 폴더 밖에서 SQLAlchemy와 함께 설치하려면 체크아웃에서 `pip install ".[db]"`를 쓰세요.

### 브라우저 화면 (v0.2)

터미널 대신 브라우저에서 같은 일을 할 수 있습니다.

```bash
uv run expcopilot ui
```

- 브라우저가 열리고 `http://127.0.0.1:8765/`에 화면이 뜹니다. 내 컴퓨터에서만 열리고 다른 컴퓨터에서는 접속할 수 없습니다. 끄려면 터미널에서 Ctrl+C를 누르세요.
- 왼쪽에 `experiments/`의 실험 목록이 나옵니다. 고르면 설계서와 대화 기록을 볼 수 있고, "이 설계 이어 가기"로 대화를 이어 갈 수 있습니다.
- "새 실험"으로 설계 대화를 시작합니다. 코드가 계산한 표는 대화 사이에 "코드 계산" 표시가 붙은 카드로 나옵니다. 확정할 때는 spec에 적힌 내용(결정, 배정 단위, 측정 기간, 계획)과 경고를 보여 주는 카드에서 "확정" 또는 "고칠 점 적기"를 고릅니다. 터미널과 같은 확인 화면 전체도 펼쳐 볼 수 있습니다.
- 확정된 실험에는 "결과 분석"이 있습니다. 결과 CSV(배정 단위 하나당 한 행, 또는 그룹별 합계)를 고르면 사본이 실험의 `data/` 폴더에 저장되고(파일 이름과 내용으로 이름을 붙임) `analyze`와 같은 검사를 받습니다. 검사를 통과하면 질문에 예·아니요·모름으로 답하고, AI 해석을 넣을지 정한 뒤 분석합니다. 검사에 실패하면 이유를 보여 주고, 판단 보류 리포트는 그대로 만들 수 있습니다. 요약과 리포트가 화면에 나오고, 나중에는 "리포트"에서 다시 볼 수 있습니다.
- 확정된 실험의 "결과 분석"과 초안의 "과거 데이터로 기준값"에는 "DB에서 가져오기"(v0.4)도 있습니다. 실험의 `queries/results.sql` 또는 `queries/baseline.sql`을 보여 주고, `expcopilot fetch`처럼 `EXPCOPILOT_DB_URL`의 DB에서 실행합니다. 화면을 시작하기 전에 변수를 설정하세요. 화면은 SQL을 보내지 않고 실험 폴더의 파일만 실행하며, 열 이름은 `user_id`와 `variant`를 씁니다.
- 큰 파일: 화면은 파일을 그대로 보내고, 서버는 받는 대로 디스크에 씁니다. 분석은 설계에 필요한 열만 읽습니다. 시험에서 300만 행(51MB)은 약 7초에 최대 0.4GB, 쓰지 않는 열이 8개 있는 134MB 파일은 약 3초에 0.17GB가 들었습니다. 아주 큰 데이터는 합계로 뽑아 넣으세요.
- 저장되는 파일(`spec.json`, `design.md`, `conversation.md`, `analysis.json`, `report.md`)과 계산은 `expcopilot design`, `expcopilot analyze`와 같습니다. 리포트의 실행 명령은 저장된 사본에 대한 `analyze` 명령입니다.
- 화면 문구를 한국어로 보려면 `EXPCOPILOT_LANG=ko`로 설정하세요. 실험 내용은 요청 언어를 따릅니다.
- 옵션: `--out`(실험 폴더), `--port`(기본 8765), `--model`(AI 해석에도 씀), `--no-browser`(주소만 출력).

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
- **의사결정 가이드:** 실험이 완전히 타당하지 않거나(검사 실패, 계획 표본 미달, 질문에 "아니요"나 "모름") Primary를 검정할 수 없으면 판단 보류, Primary나 Guardrail 중 하나라도 유의하게 나빠지면 출시 비권장, Primary가 좋아졌어도 허용 한도를 정한 Guardrail이 한도 안인지 확인하지 못하면 판단 보류, Primary가 유의하게 좋아지면 출시 검토 후보, 그 외는 개선 근거 없음입니다.
- **Guardrail**은 다중 비교를 보정하지 않고, "유의하지 않음"이 "안전함"이 아니므로 신뢰구간이 허용하는 최대 악화 폭을 보여 줍니다. Secondary 지표는 탐색용이며 판단에 쓰지 않습니다.
- **Guardrail 허용 한도 (v0.5, 비열등):** 같은 양측 (1 − α) 신뢰구간의 악화 쪽 끝이 한도 안이면 한도 안으로 봅니다(단측 α/2 검정과 같습니다). 상대 한도는 상대 변화의 신뢰구간과 비교합니다. 필요한 표본은 n_c = (z₁₋α/₂ + z₁₋β)² · v · (1 + 1/k) / m²이고, 절대 한도는 v = σ², m = 한도, 상대 한도는 v = (σ/μ)², m = −ln(1 − 한도) 또는 ln(1 + 한도)이며, 변경이 Guardrail을 바꾸지 않는다고 가정합니다. 한도 안의 작은 악화라도 유의하면 출시 비권장입니다.
- **검증 방법:** 참조값, statsmodels와의 교차 검증, 1종 오류율·검정력·신뢰구간 포함률을 각 20,000회 시뮬레이션으로 확인합니다.

## 한계

- 두 그룹, 배정 단위(사용자, 고객사 등) 하나를 무작위로 나누고 같은 단위로 분석(단위 1개당 1행), 한 번 분석하는 고정 표본, 양측 검정만 지원합니다(Guardrail 허용 한도도 같은 양측 신뢰구간의 악화 쪽 끝을 씁니다).
- 지표(v0.3): 단위별 0/1, 단위별 숫자의 평균(사용자당 매출 등, Welch t-검정), 단위별 분자·분모 합계의 비(세션당 클릭 등, delta method)를 Primary·Guardrail·Secondary로 쓸 수 있습니다. 평균과 비율은 값의 치우침에 비해 그룹이 작으면(그룹당 25 × 왜도² 이상, 그리고 30 이상이 아니면) 검정하지 않습니다.
- 지원하지 않는 것: 중앙값 같은 분위수 지표, A/B/n 테스트, 순차·베이지안·CUPED 분석, 단측 검정과 Primary·Secondary의 비열등성 검정(Guardrail은 v0.5부터 지원), 다중 비교 보정, 세그먼트 분석, 세션 단위 배정, 배정 단위와 분석 단위가 다른 설계(예: 고객사로 나누고 사용자로 분석), 사전 설계 없는 분석.
- 확인하지 못하는 것(모든 리포트에 표시): 배정이 실제로 무작위였는지, id가 한 사람 또는 한 고객사인지, 그룹·실험 간 간섭, 노출 로깅의 정확성, 봇·내부 트래픽, 일시적 반응과 계절성.
- 실험 기간과 도중 변경 여부는 사용자 진술입니다. CSV에 시각 정보가 없어 확인할 수 없습니다. DB에서 가져온 사본에는 가져온 시각이 남고, 분석이 이를 설계 확정 시각과 권장 기간에 비교합니다(V03).
- LLM은 OpenAI(Chat Completions의 tool calling)입니다. `OPENAI_BASE_URL`로 OpenAI 호환 서버를 쓸 수도 있지만 지원하지는 않습니다.

## 설정

| 변수 | 용도 |
|---|---|
| `OPENAI_API_KEY` | `design`과 `analyze`의 AI 해석에 필요합니다. OpenAI SDK가 읽습니다. |
| `EXPCOPILOT_MODEL` | 사용할 모델(기본 `gpt-6-luna`). Chat Completions API에서 tool calling을 지원해야 합니다. `design --model`이 한 번 덮어씁니다. |
| `OPENAI_BASE_URL` | OpenAI 호환 엔드포인트. best-effort이며 공식 지원하지 않습니다. |
| `EXPCOPILOT_DB_URL` | `fetch`와 화면의 "DB에서 가져오기"가 접속할 DB의 SQLAlchemy URL. 저장하지 않고, 보여 줄 때는 비밀번호를 가립니다. |
| `EXPCOPILOT_LANG` | `ko`면 도움말, `sample-size` 출력, spec을 읽기 전 오류가 한국어입니다(기본 영어). 실험에 대한 출력은 이 값과 상관없이 요청 언어를 따릅니다. |

OpenAI API 사용료는 ChatGPT 구독과 별도로 청구됩니다. 설계 대화는 대화와 설계 텍스트만, AI 해석은 설계와 집계 결과(그룹별 수)만 보냅니다. user id와 원시 행은 컴퓨터 밖으로 나가지 않습니다.

## 기여

[CONTRIBUTING.md](CONTRIBUTING.md)를 보세요. 프로젝트 문서는 [docs/PROJECT_OVERVIEW.md](docs/PROJECT_OVERVIEW.md)(목표와 범위)와 [docs/IMPLEMENTATION_PLAN.md](docs/IMPLEMENTATION_PLAN.md)(설계, 규칙, 로드맵)이고, 변경 내역은 [CHANGELOG.md](CHANGELOG.md)에 있습니다.

## 라이선스

[MIT](LICENSE)
