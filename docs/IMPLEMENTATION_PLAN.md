# Experiment Copilot — 구현 계획

> **문서 성격: 구현 계획 (살아 있는 문서)** · 대상 버전: v0.1 MVP · 최종 갱신: 2026-11-11
> 관련 문서: [PROJECT_OVERVIEW.md](PROJECT_OVERVIEW.md) (기준 문서: 목표·범위·원칙) · [CLAUDE.md](../CLAUDE.md) (작업 규칙과 문서 지도)
>
> 구현 방법(공식, 기본값, 임계값, 판단 규칙, 명령 인터페이스, 일정)의 기준이다. 구현하면서 계속 고친다.
> 목표·범위·원칙의 기준은 PROJECT_OVERVIEW.md다.

## 이 문서의 운영 규칙

이 문서는 구현하면서 계속 개선한다. **계획과 실제 구현이 다르면 문서가 틀린 것으로 보고 고친다.**

**범위.** PROJECT_OVERVIEW.md의 목표·범위·원칙 안에서만 구현 방법을 정한다. 그 밖으로 나가는 변경(핵심 범위 제외, Out of Scope 기술 도입, 원칙 완화 등)은 PROJECT_OVERVIEW.md §0.2 변경 절차를 먼저 거친다.

**언제 무엇을 고치는가**

| 상황 | 고칠 곳 |
|---|---|
| 새 결정을 내리거나 기존 결정을 바꿈 | §0.1 결정 기록 |
| 정해지지 않은 질문이 생김 / 답을 얻음 | §0.2에 추가 / 답을 얻으면 §0.1로 옮김 |
| 구현이 계획과 달라짐 (공식, 필드, 옵션, 임계값 등) | 해당 섹션을 실제 구현에 맞게 고친다. 코드와 같은 변경에 포함한다 |
| 작업을 끝냄 | §12의 작업 ID에 ✅ 표시, 주차 완료 조건 체크박스 |
| 추정·일정·확장 범위를 조정함 | §12, 조정 사유는 §0.1 |
| 새 위험을 발견함 / 위험이 해소됨 | §13 |
| v0.1에 넣지 않을 아이디어가 생김 | §16 |

**어떻게 고치는가**

- 내부 함수명처럼 사소한 세부는 구현과 함께 고친다. 동작·인터페이스·수치·범위에 영향을 주는 변경은 먼저 사용자 확인을 받고 §0.1에 기록한다.
- 결정을 뒤집을 때 기존 행은 지우지 않는다. 쟁점 칸 앞에 `[대체됨 → D-xx]`를 붙이고 새 결정을 추가한다.
- 최상위 섹션(§0~§17)의 번호와 제목은 유지한다. CLAUDE.md가 이 번호와 제목으로 참조한다. 바꿔야 하면 CLAUDE.md의 참조도 함께 고친다.
- 의미 있는 변경(결정, 범위, 일정, 구조)은 §17 변경 이력에 한 줄 남기고 위의 "최종 갱신" 날짜를 바꾼다. 오탈자 같은 사소한 수정은 git 기록으로 충분하다.

## 목차

0. [요구사항 해석과 결정 기록](#0-요구사항-해석과-결정-기록)
1. [아키텍처](#1-아키텍처)
2. [저장소 구조와 모듈 책임](#2-저장소-구조와-모듈-책임)
3. [데이터 모델](#3-데이터-모델)
4. [CLI 인터페이스](#4-cli-인터페이스)
5. [LLM Agent](#5-llm-agent)
6. [통계 엔진 명세](#6-통계-엔진-명세)
7. [설계 검증 규칙](#7-설계-검증-규칙)
8. [데이터 입력과 품질 검증](#8-데이터-입력과-품질-검증)
9. [테스트·검증 전략](#9-테스트검증-전략)
10. [산출물 형식](#10-산출물-형식)
11. [단계별 구현 순서](#11-단계별-구현-순서)
12. [4주 로드맵](#12-4주-로드맵)
13. [기술적 위험과 대응](#13-기술적-위험과-대응)
14. [완료 조건](#14-완료-조건)
15. [의존성](#15-의존성)
16. [후속 버전 후보](#16-후속-버전-후보)
17. [변경 이력](#17-변경-이력)

---

## 0. 요구사항 해석과 결정 기록

### 0.1 확정한 결정

요구사항에서 모호하거나 서로 충돌하는 부분을 다음과 같이 정했다.

| ID | 쟁점 | 결정 | 근거 |
|---|---|---|---|
| D-01 | OpenAI SDK 의존과 "특정 회사에 종속되지 않음" 조건의 충돌 | OpenAI SDK의 **Chat Completions API**를 쓴다. `OPENAI_BASE_URL`로 OpenAI 호환 엔드포인트를 지정할 수 있지만 공식 지원은 OpenAI뿐이다(그 외는 best-effort). LLM 없이 계산·검증·분석이 동작하는 경로를 제공한다 | 오픈소스 사용자의 API 키 부담 완화, 테스트 용이성. Chat Completions가 호환 엔드포인트에서 가장 널리 지원됨 |
| D-02 | "Agent"의 범위 | 대화형 tool-calling 루프는 `design`에만 쓴다. `analyze`는 결정론적 파이프라인이고, LLM은 해석을 위해 한 번만 호출한다 | 예측 가능성과 테스트 가능성. 모호함이 있는 곳(설계)에만 Agent를 쓴다 |
| D-03 | LLM의 추천 역할과 "숫자 생성 금지" 원칙의 경계 | 수치 입력은 출처(`user`/`default`)와 **사용자 발화 원문 인용(evidence)** 을 반드시 기록한다. 인용이 실제 사용자 발화에 없거나 값과 맞지 않으면 거부한다. 계산 도구는 LLM에게서 숫자를 받지 않고 spec만 읽는다 | 원칙 3을 프롬프트가 아닌 구조로 보장 |
| D-04 | α·검정력 기본값이 "임의 생성"에 해당하는가 | α=0.05, 검정력=0.80, 배정 50:50, 트래픽 포함 비율 100%는 **시스템 기본값**이다. `source=default`로 표기해 사용자에게 보여 준다. LLM은 사용자 발화 인용 없이 바꿀 수 없다 | 업계 관례값을 투명하게 사용 |
| D-05 | MDE가 상대값인지 절대값인지 모호 | `mde_type`(`relative`/`absolute`)은 필수이며 기본값이 없다. 출력할 때는 항상 두 표현을 함께 보여 준다 | 가장 흔한 입력 오류 |
| D-06 | 검정 방법이 정해지지 않음 | 양측 **2-비율 z-검정(비합동 분산, unpooled)** + 같은 표준오차를 쓰는 **Wald 신뢰구간**. 표본 크기 공식도 같은 분산 가정을 쓴다 | 설계·검정·신뢰구간이 일관된다. "p<α인데 CI가 0을 포함" 같은 모순이 생기지 않아 초보자가 덜 혼란스럽다. 대표본에서 합동 분산 방식과 차이는 무시할 만하다(예: 14,749 vs 14,751) |
| D-07 | "양측 검정을 기본값"이 단측 검정 허용을 뜻하는가 | v0.1은 양측만 지원한다 | 결과를 본 뒤 단측으로 바꾸는 오남용 방지, 범위 축소 |
| D-08 | [Guardrail 처리 대체됨 → D-22] 지표가 여러 개일 때 표본 크기와 의사결정 | 표본 크기는 Primary 기준으로만 계산한다. 의사결정도 Primary로만 한다. Secondary는 "탐색적(다중 비교 보정 없음)"으로 표기하고, Guardrail은 바람직하지 않은 방향으로 유의하게 변하면 플래그를 단다 | 다중 비교 문제를 단순한 규칙으로 통제 |
| D-09 | Secondary/Guardrail로 연속형 지표를 추천할 수 있음 | 설계서에 기록은 하되 `type=unsupported`(v0.1 분석 미지원, 수동 확인 필요)로 표시한다. Primary는 반드시 `binary` | 추천 범위와 분석 범위의 불일치 해소 |
| D-10 | CSV 형식이 정해지지 않음 | 정본은 **사용자 단위 행**(`user_id, variant, <지표 컬럼…>`). 보조로 **그룹별 집계형**(`variant, users, <지표 컬럼…>`)을 지원한다(Should). 컬럼 매핑은 CLI 옵션과 spec으로 하며 LLM을 쓰지 않는다 | 품질 검증은 사용자 단위 데이터에서만 가능. 집계 수치만 가진 마케터도 지원 |
| D-11 | [교차 배정 예외 대체됨 → D-20] 결측·중복 데이터 처리 | **추측하지 않는다.** 결측, 같은 그룹 안의 중복, 알 수 없는 그룹 값은 FAIL로 분석을 막고 수정 방법을 안내한다. 예외: 두 그룹에 동시에 속한 사용자는 전체의 1% 이하일 때만 제외하고 경고한다 | "모르는 값을 만들지 않는다" 원칙을 데이터에도 적용 |
| D-12 | 일일 트래픽의 정의 | "하루에 새로 실험에 들어오는 고유 대상 사용자 수"로 정의한다. 재방문자가 많으면 실제 기간이 늘어난다는 가정을 결과에 명시한다 | 사용자 단위 배정에서 흔한 기간 과소추정 |
| D-13 | 실험 기간 산정 | 필요 일수를 올림한 뒤 **7일 단위로 올림**한다(최소 7일). 권장 기간이 56일을 넘으면 경고한다 | 요일 효과 반영, 지나치게 긴 실험 방지 |
| D-14 | [분석 시 처리 대체됨 → D-21, D-23] 종료 기준 | 고정 표본: "두 그룹 모두 계획 표본에 도달하고 권장 기간이 지난 뒤 한 번 분석한다." 분석 시 표본이 부족하면 `SAMPLE_NOT_REACHED` 플래그와 peeking 경고를 붙인다 | 고정 표본 설계의 전제 |
| D-15 | LLM에 보내는 데이터 | 집계 통계와 설계 텍스트만 보낸다. 원시 행과 `user_id`는 보내지 않는다 | 개인정보 보호, 비용 |
| D-16 | statsmodels의 위치 | 런타임 계산은 SciPy·NumPy로 직접 구현한다. statsmodels는 테스트에서 교차 검증용으로만 쓴다(dev 의존성) | 설치 경량화, 리포트에 공식을 그대로 명시 가능 |
| D-17 | [대체됨 → D-24] 로드맵 조정 | 추론 통계(z-검정, 신뢰구간, SRM) 순수 함수를 3주 차에서 **1주 차로 앞당긴다**. 3주 차는 데이터 입출력·품질 검증·리포트에 집중한다 | LLM 없는 핵심을 먼저 완성하면 2주 차 Agent가 늦어져도 쓸 수 있는 도구가 남는다. 3주 차 부담도 줄어든다 |
| D-18 | 산출물 형식과 위치 | `experiments/<id>/` 아래 `spec.json`(정본), `design.md`, `analysis.json`, `report.md` | DB 없이 리뷰·버전 관리 가능 |
| D-19 | 문서 운영 방식 | PROJECT_OVERVIEW.md는 쉽게 바뀌지 않는 기준 문서(승인 후 변경), IMPLEMENTATION_PLAN.md는 구현하면서 계속 고치는 문서, CLAUDE.md는 지켜야 할 규칙과 읽어야 할 문서만 담고 구현 세부를 옮겨 적지 않는다 | 사용자 결정 (2026-10-24). 중복을 없애 문서 간 불일치를 막는다 |
| D-20 | 두 그룹에 동시 배정된 사용자 처리 | 1명이라도 있으면 FAIL(Q06)로 분석을 막는다. 자동으로 제외하지 않고, 원인(배정 로직, ID 매핑, 로그 결합 오류)을 확인해 원본 데이터를 고치도록 안내한다 | 사용자 리뷰 반영. 원인을 모르는 교차 배정은 배정 자체의 결함일 수 있다. 일부를 빼고 분석하면 편향된 결과가 믿을 만한 결과처럼 보인다 |
| D-21 | 계획 표본 미달 시 판단 | 의사결정 가이드는 항상 `HOLD`다. 관측 결과는 "중간 관측 결과 (참고용, 의사결정 근거 아님)"으로만 보여 준다. 유의하지 않은 결과도 "효과 없음"으로 결론 내지 않는다 | 사용자 리뷰 반영. 고정 표본 설계에서 계획 표본 전 결과는 1종 오류가 α보다 커지고(peeking), 유의하지 않은 결과는 검정력이 부족하다 |
| D-22 | 판단 구조 | 분석 결과를 ① 통계 결과(지표별 outcome 4값) ② 실험 타당성(충족/미완료/무효) ③ 의사결정 가이드(`LAUNCH_CANDIDATE`, `NO_CLEAR_BENEFIT`, `DO_NOT_LAUNCH`, `HOLD`)로 나눈다(§6.7). 기존 판정 코드 6개와 플래그 4개를 대체한다. Guardrail은 보정 없이 각각 α로 검정하고, 하나라도 유의하게 악화되면 `DO_NOT_LAUNCH`다. 유의하지 않은 Guardrail은 안전의 증거로 쓰지 않는다 | 사용자 리뷰 반영. "유의함", "믿을 수 있음", "출시해도 됨"을 분리해 단정을 막는다. 코드를 늘리지 않고 층으로 나눠 규칙을 표 하나로 표현한다 |
| D-23 | 종료 조건과 운영 조건의 검증 가능성 | 확인 항목을 (a) 데이터로 확인, (b) 사용자 진술, (c) 확인 불가로 나눈다(§6.7.2). (b)는 `analyze`가 고정 질문으로 묻고, "아니요"는 무효, "모름"은 미완료로 처리한다. (c)는 판단에 쓰지 않고 리포트에 항상 표시한다. (b)·(c)를 "확인됨"으로 표현하지 않는다(§10.4) | 사용자 리뷰 반영. CSV에는 기간과 운영 이력이 없다. 확인하지 않은 사실을 확인한 것처럼 보이지 않게 한다 |
| D-24 | 로드맵 | 주차 목표를 W1 구조·ExperimentSpec·표본 크기, W2 설계 Agent·설계서(M1: 설계 기능만으로 사용 가능), W3 CSV 검증·통계 분석·리포트, W4 E2E·안정화·공개로 맞춘다. 추론 통계는 W3로 되돌리고, W1 버퍼가 남으면 앞당긴다 | 사용자 결정. 2주 차 끝에 독립적으로 쓸 수 있는 결과물을 확보한다 |
| D-25 | 사전 설계 없는 분석 | v0.1에서 제외한다(Could). `analyze`는 `status=designed`인 spec만 받는다 | 사후 분석은 계획 표본과 종료 조건을 판단할 수 없어 항상 `HOLD`가 된다. 판단 경로와 CLI 옵션이 줄어든다 |
| D-26 | LLM 해석의 숫자 | 해석 텍스트에 숫자를 쓰지 못하게 한다(지표 이름·variant key 안의 숫자는 예외). 위반하면 1회 다시 요청하고, 그래도 있으면 해석 섹션을 생략한다. 기존 "수치 근거 검사(Should)"를 대체한다 | 숫자 집합 대조보다 단순하고 빠짐없이 검사할 수 있다. 수치는 바로 위 결정론적 섹션에 이미 있다 |
| D-27 | 정규 근사 조건 미충족 | Fisher 정확 검정 참고값을 없앤다. 해당 지표의 outcome은 `not_testable`이고, Primary면 `HOLD`다 | 판단에 쓰지 않는 다른 검정의 p-value를 보여 주면 혼란을 준다. 정확 검정은 후속 버전 |
| D-28 | 프로젝트 이름 (O-4 일부) | 배포명과 GitHub 저장소 이름은 `experiment-copilot`, Python 모듈 이름은 `experiment_copilot`이다(모듈 이름에는 하이픈을 쓸 수 없음). 로컬 폴더 이름은 저장소 이름과 달라도 된다 | 사용자 결정 (2026-10-24). 2026-10-24 기준 PyPI에 같은 이름이 등록돼 있지 않음(배포 전에는 예약되지 않음) |
| D-29 | 라이선스 (O-3) | MIT. 저작권자 표기는 `Experiment Copilot contributors` | 사용자 결정 (2026-10-24). 가장 단순하고 허용적이며, 1인 프로젝트라 특허 조항의 필요성이 낮다 |
| D-30 | CLI 명령 이름 (O-4) | `expcopilot` | 사용자 결정 (2026-10-24). 짧게 입력할 수 있다 |
| D-31 | Python 버전 (O-5) | 지원 최소 버전은 3.11(`requires-python = ">=3.11"`). 개발 환경도 `.python-version`으로 3.11에 고정해, 최소 버전에서 테스트한다 | 사용자 결정 (2026-10-24). 로컬에서 더 높은 버전으로만 개발하면 3.11에서 깨지는 코드를 놓칠 수 있다 |
| D-32 | MDE를 적용하는 방향 (§6.2에 없던 부분) | 목표 전환율은 Primary 지표의 `desired_direction`을 따른다. increase면 `p_c×(1+MDE)`·`p_c+MDE`, decrease면 `p_c×(1−MDE)`·`p_c−MDE`. `sample-size` 명령에는 `--decrease` 옵션을 둔다 | 사용자 결정 (2026-10-24). 낮을수록 좋은 지표(오류율 등)에서 목표값과 표본이 지표 의미에 맞는다. 예: 기준 10%, 상대 10%에서 증가 14,749명, 감소 13,493명 |
| D-33 | statsmodels 교차 검증의 적용 범위 | 가정이 다른 statsmodels(귀무가설 합동 분산)와의 "상대 오차 2% 이내" 비교는 배정 40~60%, 상대 MDE 10% 이하에서만 한다. 그 밖의 범위는 같은 가정의 독립 계산(참조값 정수 일치, 목표 검정력을 내는 최소 표본)으로 확인한다 | W1-3에서 측정한 두 공식의 차이: 40~60% 배정에서 상대 MDE 10%까지 최대 1.45%, 20%에서 3.1%, 30%에서 6.2%, 30:70 배정에서 2.4%. 구현 오류가 아니라 분산 가정의 차이이며, 우리 공식은 실제로 쓰는 비합동 분산 검정의 검정력을 맞춘다 |
| D-34 | 기본 모델과 tool calling 방식 | Chat Completions(D-01)를 유지한다. 기본 모델은 `gpt-6-luna`, 요청마다 `reasoning_effort: "none"`을 보낸다. 다른 모델은 `EXPCOPILOT_MODEL`로 고를 수 있지만, Chat Completions에서 tool calling을 지원해야 한다 | 사용자 결정 (2026-10-24). 2026-10-24 OpenAI 문서 기준으로 `gpt-6-astra`·`gpt-6.1-sol`은 tool calling에 Responses API가 필요하고, `gpt-6-luna`·`gpt-6-sol`만 `reasoning_effort: "none"`일 때 Chat Completions에서 tool calling을 지원한다. 계산·판정은 코드가 하므로 가장 빠르고 저렴한 모델로 시작하고, W2-6 실제 시나리오에서 품질이 부족하면 다시 정한다. **W2-6 재검토 (2026-11-05, 사용자 결정):** 기본 모델은 `gpt-6-luna`로 유지하고, 품질이 더 필요하면 `--model gpt-6-sol`(또는 `EXPCOPILOT_MODEL`)로 고른다. 같은 시나리오에서 luna는 13번 중 대부분 확정까지 갔지만 외국어 섞임 3번, 지어낸 답 기록 시도 약 6번(모두 거부), 질문 없는 메시지 3번이 있었고, sol은 5번 동안 그런 문제가 없었다. 비용은 대화 1번에 luna 약 1센트, sol 약 10~20센트(추정)다 |
| D-35 | 실험 폴더 이름(slug)을 정하는 방법 | `design` 명령에 `--name` 옵션을 두지 않는다. slug는 LLM이 대화 중에 제안하고, 규칙에 맞는 제안이 없으면 `experiment`다 | 사용자 결정 (2026-11-05). 사용자가 slug 규칙(`^[a-z0-9-]{3,40}$`)을 알아야 하는 옵션은 불편하고, 폴더 이름은 LLM이 정해도 충분하다. W2-5에서 만든 `--name`은 같은 날 제거했다 |
| D-36 | LLM 요청의 시간·길이 제한 | 요청 1번은 `LLM_TIMEOUT_SECONDS`(60초)까지 기다리고, 출력은 `LLM_MAX_OUTPUT_TOKENS`(4000)로 제한한다. 시간 초과는 SDK 기본 재시도(2번) 뒤 오류로 끝낸다 | 사용자 결정 (2026-11-05). W2-6 실제 실행에서 요청 하나가 10분 넘게 응답하지 않았다. SDK 기본값(10분, 재시도 2번)이면 최악 30분 동안 멈춘 것처럼 보인다. 정상 응답은 수 초, 도구 인자는 1천 토큰 안팎이었다 |
| D-37 | 설계 대화 기록 | `design` 명령이 대화를 실험 폴더의 `conversation.md`에 자동으로 덧붙인다. 확정 단계에서 화면에 보여 준 설계(요약과 입력 표)도 텍스트 블록으로 적는다(2026-11-08). 사람이 읽는 기록일 뿐이고, 이어서 진행할 때는 여전히 spec만 쓴다(§5.1) | 사용자 결정 (2026-11-06). M1·W4의 "대화 기록 보관"을 손으로 복사하지 않게 한다. 기록은 로컬에만 있고 LLM에 다시 보내지 않으며, 기본 출력 폴더 `experiments/`는 git에서 제외된다 |
| D-38 | 배정 단위 | 배정 단위를 사용자로 한정하지 않는다. spec의 `randomization_unit`은 단위 이름(기본 `user`, 예: `고객사`)이고, 배정 단위 = 분석 단위(결과 한 행 = 단위 하나)다. 설계서·리포트의 수 표현은 이 단위를 쓴다 | 사용자 결정, 기준 문서 1.2 승인 (2026-11-07). 고객사나 매장 같은 단위의 실험(예: 입점 공방에 전화)을 다룬다. 통계 계산은 같다 |
| D-39 | 탐색형 설계 대화 | 설계 대화를 단계별 인터뷰로 바꾼다: 상황·결정 → 개입·비교군 → 대상·시점·배정 단위 → 측정 → 실현 가능성 → 위험 → 요약 확인. 한 번에 1~2개를 묻고, 단계마다 선택지와 장단점, 추천을 설명한다. 모든 단계를 다루기 전에는 확정 단계로 가지 않는다. 요약은 확정 단계와 함께 보이고, 터미널의 y/N 확인이 사용자의 동의다(거절하면 바꿀 점을 받아 대화를 이어 간다) | 사용자 결정 (2026-11-07). v0.1 대화는 숫자 세 개를 묻고 끝나서, 무엇을 실험할지 모르는 사용자를 돕지 못했다(§12.6). 기본 모델은 `gpt-6-luna` 그대로 둔다(사용자 결정) |
| D-40 | 설계서의 새 항목 | spec에 `context`(상황 `situation`, 결정 `decision`), `measurement_window`(결과를 세는 기간), `risks`(위험과 대응)를 더한다. 결정과 측정 기간이 비어 있으면 경고한다(D016, D017) | 사용자 결정 (2026-11-07). 경고라서 확정을 막지 않고, 도구 결과에 실려 모델이 빈 항목을 묻게 한다. 이전 spec은 그대로 읽힌다 |
| D-41 | 출력 언어 (O-2 변경) | 실험이 있는 출력은 요청 원문에 한글이 있으면 한국어, 아니면 영어다(`text.language`). `design.md`·`report.md`·`conversation.md`, spec.json·analysis.json에 코드가 쓰는 문장(검증 메시지, 계획의 방법·가정·종료 기준, 확인 항목, 판단 근거·다음 행동), 그 실험에 대한 터미널 출력(`design`·`validate`·`analyze`)이 모두 그 언어를 따른다. 실험이 없는 출력(도움말, `sample-size`, spec을 읽기 전 오류)은 `EXPCOPILOT_LANG`(`ko`·`en`, 없으면 `DEFAULT_LANGUAGE`)을 따른다. 코드값(`LAUNCH_CANDIDATE`, `valid`, `binary` 등)·JSON 키·식별자, Typer·Click의 틀 문구(Usage, Options, `--help` 설명 등), pydantic·OpenAI가 준 오류 원문, `stats`의 수학적 입력 오류 원문은 영어로 남는다. LLM에게 주는 프롬프트와 도구 결과도 영어다. 번역은 영어 문장을 키로 하는 한국어 사전(`text_ko.py`)과 `text.tr(lang, 문장, **값)` 하나로 한다(gettext·템플릿 엔진 없음) | 사용자 결정 (2026-11-07): 언어는 요청 언어로 자동, 범위는 터미널 전체, 실험이 없는 출력은 환경 변수. 같은 spec이면 늘 같은 언어로 나오고(CLAUDE.md 규칙 7), LLM 해석이 요청 언어를 따르는 방식(§5.6)과 같다. 사전에 없는 문장은 `KeyError`라 테스트(§9)로 빠짐없이 막는다 |
| D-42 | 판단 보류 때의 현재까지의 방향 | `HOLD`이고 지표가 계산됐고 Primary를 검정할 수 있으면, 코드 규칙으로 "현재까지의 방향 (결론 아님)"을 붙인다: Primary가 가리키는 방향(개선·악화·알 수 없음, 중간 결과의 outcome 그대로), 계획 표본 대비 진행률, 주의 문구, 판단하려면 필요한 것. 미완료뿐 아니라 무효(배정 비율 이상, 질문에 "아니요")일 때도 보여 주고, 무효이면 데이터가 치우쳐 방향이 틀릴 수 있다고 먼저 경고한다. 품질 검사 실패(지표 미계산)와 Primary 검정 불가일 때는 없다. 판단 코드는 그대로 `HOLD`다. `analysis.json`에는 숫자 없이 방향과 진행률만 남기고(`Decision.provisional`), 문장과 신뢰구간은 리포트가 만든다. LLM 해석 payload에는 넣지 않는다(LLM이 방향을 강화하지 못하게). U02는 계획서 문구대로 "결과를 보고" 멈췄는지만 묻는다: 결과와 상관없는 사정으로 일찍 멈춘 실험은 "예"로 답하고 표본 미달(미완료)로 남는다 | 사용자 결정 (2026-11-07): 실험이 계획대로 끝나지 않아도 데이터가 가리키는 쪽을 알고 싶다는 피드백(§12.6). 범위는 무효까지(사용자 선택, 추천안은 미완료만이었다), U02는 계획서 문구, 이름은 "현재까지의 방향 (결론 아님)"(§10.4가 미완료·무효 결과를 "결론"이라 부르지 못하게 하므로 "잠정 결론"은 쓰지 않는다). U02 코드 문구가 "결과를 보고"를 빠뜨려 어떤 조기 중단도 무효로 만들고 있었다 |
| D-43 | 유입량의 기간 단위 | 신규 대상 수를 하루(`daily_eligible_users`)뿐 아니라 주(`weekly_eligible_users`)·월(`monthly_eligible_users`) 단위로도 사용자가 말한 그대로 기록한다(정수, 1 이상). 하루 평균은 코드가 `값 ÷ DAYS_PER_WEEK` 또는 `값 ÷ DAYS_PER_MONTH`(30)로 계산하고(`design.daily_eligible`), 1보다 작아도 된다. 세 필드 중 하나만 쓴다: Agent가 하나를 기록하면 나머지를 지우고 도구 결과에 알린다. 손으로 쓴 spec에 둘 이상이면 D018 오류다. 설계서와 확인 화면에는 사용자가 말한 값과 하루 평균(파생값)을 함께 보여 준다 | 사용자 결정 (2026-11-09, 한 달은 30일). 2026-11-08 시험 실행에서 사용자가 한 달 단위로 말했지만 도구가 하루 정수만 받아 다시 물었고, 사용자가 하루 단위로 어림해 답해 실제의 몇 배가 기록됐다. LLM은 나눗셈을 할 수 없으므로(CLAUDE.md 규칙 2) 단위 변환을 코드로 옮긴다 |
| D-44 | 실현 가능성 표 | 새 도구 `feasibility`(인자 없음)가 기간별로 감지할 수 있는 최소 효과를 계산한다(§6.4.1). 기준 비율이 기록돼 있으면 그 값 하나, 없으면 `BASELINE_GRID`의 여러 값에 대해 계산한다. 기간은 코드가 유입량에 맞춰 고른다: `HORIZON_GRID_DAYS` 중 그룹마다 `FEASIBILITY_MIN_UNITS_PER_GROUP`(100) 단위 이상을 모으는 가장 짧은 기간과 그다음 두 기간, 남은 기간이 셋보다 적거나 어느 기간도 못 미치면 마지막 세 기간이다. 정규 근사가 맞지 않을 수 있는 칸(어느 그룹이든 기대 성공·실패 수가 `MIN_CELL_COUNT` 미만)은 표시한다 | 사용자 결정 (2026-11-09, 기간은 "유입량에 맞춰 코드가 자동"). 시험 실행에서 기준 비율을 모르자 아무 숫자도 나오지 않았고, 유입이 적으면(예: 월 13곳이면 30% → 45%에 약 25개월) 오래 걸린다는 사실을 알려 주지 못했다. 일반 챗봇은 대략이라도 답하는 지점이라 차별점이 거꾸로 됐다. 기간과 기준 비율 후보는 LLM이 아니라 config가 정한다 |
| D-45 | 코드 계산 결과의 직접 표시 | `mde_tradeoff`·`feasibility` 결과와, 도구가 계획(표본·기간)을 새로 계산하거나 바꾼 때의 계획 요약을 코드가 터미널에 표로 보여 주고(제목 "코드 계산: …") `conversation.md`에도 같은 표를 적는다. LLM은 같은 행을 도구 결과로 받아 설명만 하고, 표의 숫자를 다시 옮기지 않고 행·열을 가리킨다(2026-11-09 실제 모델이 표 숫자를 틀리게 옮기고 그룹 수를 직접 더했다). 도구 결과에는 기간별 합계(`n_total`)와 기간 이름을 함께 준다 | 사용자 결정 (2026-11-08, "AI 말과 코드 확인 구분"). LLM이 옮겨 적는 숫자는 틀릴 수 있고, 사용자가 어떤 숫자가 계산된 것인지 알 수 없었다 |
| D-46 | 설계 대화 답변의 문자 검사 | 모델이 사용자에게 쓰는 글에 요청 언어의 문자(한국어: 한글·라틴·그리스, 영어: 라틴·그리스) 밖의 글자나 CJK 기호(U+3001~U+303F)가 있으면 보여 주지 않고 같은 요청을 한 번 더 보낸다(`LLM_OUTPUT_MAX_RETRIES`). 사용자 메시지에 나온 글자는 허용한다. 다시 받아도 남으면 그대로 보여 준다(모델 글을 코드가 고치지 않는다) | 사용자 결정 (2026-11-08, "대화 품질 보완"). 시험 실행에서 "મ】【。"가 섞여 나왔다 |
| D-47 | 설계 멈춤 | 새 도구 `pause_design`(인자 `user_agreed`: 멈추는 데 동의한 사용자의 말, 마지막 사용자 메시지에서 그대로 인용해야 한다. 2026-11-09 실제 모델이 묻지 않고 멈춰서 더했다)으로 대화를 `paused`로 끝낸다. 모델은 사용자가 먼저 알아 와야 할 것이 있어 설계를 끝낼 수 없을 때, 무엇이 빠졌고 어떻게 알 수 있는지 말하고 여기서 멈출지 묻고, 동의하면 부른다. CLI가 `/show`와 같은 요약(빠진 입력은 사람이 읽는 이름으로, 미결 질문 포함)과 이어 가는 명령을 보여 주고 `conversation.md`에 적는다 | 사용자 결정 (2026-11-09, "AI가 묻고 코드가 정리"). 시험 실행은 끝낼 방법이 없어 "알았어"만 오가다 끝났다 |
| D-48 | 설계서 읽는 법 | `design.md` 맨 위(생성 파일 안내 다음)에 부분마다 누가 썼고 무엇으로 확인했는지 표로 적는다: 요청(사용자 원문), 상황·가설·변형·지표·위험·미결 질문·가정(design 대화에서는 AI가 정리, 코드는 내용을 확인하지 않고 사용자가 말하지 않은 숫자만 막음, 확정할 때 사용자가 확인), 입력값의 "사용자" 값(design 대화에서는 코드가 인용 문장을 대화 원문과 대조), 기본값·파생값과 표본·기간·종료 기준·확인 항목·검증(코드, 같은 입력이면 같은 결과) | 사용자 결정 (2026-11-09, 맨 위 표). 손으로 쓴 spec도 같은 설계서를 쓰므로 "AI가 썼다"고 단정하지 않는다(CLAUDE.md 규칙 6) |
| D-49 | 가정한 기준 비율 | 기준 비율을 알 수 없으면 사용자가 그럴듯한 값을 골라(예: 실현 가능성 표의 행) 자기 말로 말하고, Agent가 `record_inputs`에 `assumed: true`로 기록한다. 출처는 `assumed`(사용자 가정)로 남고 evidence 검증은 같다. 기준 비율에만 쓸 수 있다. 가정값이면 D019 경고: 실제 비율이 다르면 같은 표본으로 감지할 수 있는 효과가 달라지니 분석 때 대조군의 관측 비율과 비교하라고 알린다. 모델은 값을 대신 고르지 않는다 | 사용자 결정 (2026-11-09, "가정 기준 비율까지"). 2026-11-09 실제 모델 시험에서 기준 비율을 끝내 알 수 없으면 멈추는 것 말고 길이 없었다. 고정 표본 검정 자체는 가정과 무관하게 타당하고, 가정이 틀리면 검정력만 달라진다. 확인한 값과 진술을 구분한다(CLAUDE.md 규칙 6) |
| D-50 | 가정한 기준 비율과 관측 비교 | 설계의 기준 비율이 가정값(D-49)이고 Primary 지표가 계산됐으면 `analyze`가 가정한 비율, 대조군의 관측 비율, 설계의 목표 비율, 관측 비율에서 실제 그룹 크기로 감지할 수 있었던 가장 가까운 비율(`stats.min_detectable_rate`, §6.4.1. 관측 비율이 0이나 1이면 계산하지 않는다)을 `AnalysisResult.assumed_baseline`에 숫자로 남기고, `report.md`의 Primary 표 아래에 문장으로 쓴다. 판단(③)은 바꾸지 않고 LLM 해석 payload에도 넣지 않는다 | 사용자 결정 (2026-11-09, "가정 비율 비교 추가"). D019가 "분석 때 대조군 비율과 비교하라"고 안내만 했다. 관측된 효과가 아니라 관측된 기준 비율로 다시 계산하므로, 관측 효과로 검정력을 구하는 사후 검정력과 다르다 |
| D-51 | 로컬 화면 (v0.2, 기준 문서 1.3) | `expcopilot ui`가 표준 라이브러리 `http.server`로 `127.0.0.1`에만 서버를 열고 브라우저에서 HTML·JS 화면을 보여 준다. 새 의존성·웹 프레임워크·프론트엔드 빌드가 없다. 화면은 입력과 표시만 하고, 설계 대화는 CLI와 같은 `design_agent.run`을 대화마다 스레드 하나에서 돌리며 `Session`의 입력·확인을 큐로 기다린다. 파일 저장과 대화 기록은 CLI와 같은 `cli_design.DesignFiles`를 쓴다. 첫 단계(UI-1)는 실험 목록, 설계 대화(코드 계산 표·확정), 설계서·대화 기록 보기이고, 분석 화면은 UI-2다. 다른 사이트가 이 서버를 부르지 못하게 `Host`가 `127.0.0.1:<port>`나 `localhost:<port>`가 아니면 거절하고, POST는 `application/json`만 받는다 | 사용자 결정 (2026-11-10): 기준 문서 변경 승인, 기술 방식 A(표준 라이브러리 서버 + HTML/JS), 설계 화면부터. Streamlit은 입력마다 화면 코드를 다시 실행해 도구를 여러 번 부르는 대화 루프와 맞지 않고, FastAPI는 의존성이 둘 늘어난다. 지역 단일 사용자에는 표준 라이브러리로 충분하다 |
| D-52 | [파일 전송 방식만 대체됨 → D-54] 로컬 화면의 분석 (UI-2) | 확정된 실험의 화면에서 결과 CSV를 브라우저 파일 선택으로 고르면, 화면이 파일 바이트를 그대로(JSON 안의 base64) 로컬 서버로 보낸다. 서버는 CSV로 읽히는지 확인한 뒤 사본을 `<실험 폴더>/data/<원래 이름>-<SHA-256 앞 8자>.csv`로 저장한다(내용이 같으면 같은 이름이고, 내용이 다르면 이름이 달라 기존 사본을 덮어쓰지 않는다). 분석은 그 사본으로 CLI와 같은 순서를 따른다: 품질 검사 → 통과하면 확인 질문(U01~U04)을 보여 주고 답을 받는다(실패하면 묻지 않는다) → `analysis.analyze` → AI 해석(기본 켬, 끌 수 있음) → spec 폴더에 `analysis.json`·`report.md` 저장(CLI처럼 덮어쓴다). 리포트의 실행 명령은 같은 결과를 내는 `expcopilot analyze <사본> --spec <spec>` 명령이다 | 사용자 결정 (2026-11-11): 파일 선택 후 실험 폴더에 사본, 데이터 검사 통과 뒤 질문, AI 해석 기본 켬. 사본이 있어야 리포트의 재현 정보(경로, SHA-256, 명령)가 실제 있는 파일을 가리킨다. 원시 데이터는 컴퓨터 밖으로 나가지 않고, LLM에는 CLI처럼 집계만 간다 |
| D-53 | 집계형 CSV 입력 (D-10의 Should 구현) | `analyze`와 화면이 그룹당 한 행(`variant, users, <지표 열…>`)인 집계형 CSV를 받는다. 형식은 `--format auto\|user\|aggregated`로 정하고, 기본 `auto`는 `users` 열이 있고 ID 열이 없으면 집계형이다. 집계형에는 Q01(열), Q03(설계에 있는 변형이 그룹마다 한 행), Q04(`users`와 지표 값이 0 이상 정수이고 전환 수 ≤ `users`), Q07(그룹마다 `users` > 0)을 적용한다. 원본이 없어 확인할 수 없는 Q02·Q05·Q06은 `skipped`로 남기고 U05를 묻는다. U05는 빈 값까지 묻는다(Q02도 건너뛰므로). 같은 그룹이 두 줄이면 더하지 않고 Q03 실패다(CLAUDE.md 규칙 15). 통계 계산과 판단 코드는 같은 수의 사용자 단위 데이터와 같다. 타당성 충족이어도 판단 근거와 리포트는 "합계로 할 수 있는 데이터 검사는 모두 통과"라고 쓰고 확인하지 못한 것을 적는다 | 사용자 결정 (2026-11-11, "업로드 개선과 집계형 CSV 먼저"). 원본이 수억 행이어도 웨어하우스에서 GROUP BY 한 번이면 몇 줄이 되고, 집계 수치만 가진 사용자도 쓸 수 있다. 데이터로 확인하지 못한 것은 사용자 진술로 남는다(CLAUDE.md 규칙 6) |
| D-54 | 화면의 CSV 전송 방식 (D-52 변경) | 화면이 파일을 base64 JSON이 아니라 원본 바이트 그대로(`Content-Type: application/octet-stream`) 보내고, 파일 이름·열 이름·인코딩은 주소의 쿼리로 보낸다. 서버는 `UPLOAD_CHUNK_BYTES`씩 읽어 `data/`의 임시 파일에 쓰면서 SHA-256을 계산한다. CSV로 읽히면 임시 파일을 사본 이름으로 바꾸고, 읽히지 않으면 지운다. 사본 이름 규칙과 분석 흐름은 D-52 그대로다 | 사용자 결정 (2026-11-11). base64 JSON은 업로드하는 동안 브라우저와 서버에 파일 크기의 몇 배를 올렸다(문자열 변환, JSON, 디코딩). `application/octet-stream`도 CORS 단순 요청이 아니어서 다른 사이트의 요청은 사전 요청(preflight)에서 막힌다(D-51 보안 그대로). 분석 자체의 메모리는 바뀌지 않는다(2026-11-11 측정: 파일 크기의 약 13배, 300만 행 51MB에 0.65GB·약 24초, §16) |
| D-55 | 결과 데이터 준비와 데이터 출처 | 설계 대화가 배정 기록(어느 단위가 어느 그룹인지)과 지표마다 그 값이 어디에 기록되는지를 묻고, spec의 `assignment_source`와 `Metric.data_source`에 사용자의 말로 남긴다. AI가 정리하는 다른 글처럼 숫자 검사만 한다. 비어 있으면 경고한다(D020 배정 기록, D021 binary 지표). `design.md`에 "결과 데이터 준비" 섹션을 코드가 spec에서 만든다: 실험하는 동안 남길 기록(배정과 지표: 무엇을, 어디에), 분석용 CSV의 열(이름, 내용, 값)과 첫 줄, 집계형 CSV 대안과 그때 묻는 U05, 데이터는 종료 기준을 채운 뒤 한 번 뽑는다는 안내. SQL 예시는 넣지 않는다 | 사용자 결정 (2026-11-11): "기록 항목 + CSV 형식", "출처도 묻고 저장". 실험이 끝난 뒤에야 노출이나 지표가 기록되지 않았다는 것을 알게 되는 일을 막는다. 배정 기록의 출처는 지표 출처와 같은 이유로 함께 넣었다(구현하며 정함, 사용자 검토 필요). SQL은 회사마다 문법이 달라 그대로 실행되지 않는다 |
| D-56 | 연속형·비율 지표 (v0.3, 기준 문서 1.4) | 지표 `type`에 `continuous`(배정 단위별 수치의 평균)와 `ratio`(배정 단위별 분자 합계 ÷ 분모 합계)를 더한다. 둘 다 Primary·Secondary·Guardrail로 쓸 수 있다. 연속형은 Welch t-검정과 그 신뢰구간(§6.5.1), 비율은 delta method로 분산을 추정한 z-검정(§6.5.2)이다. 상대 개선 신뢰구간은 이항과 같은 로그 척도다. 근사 조건은 그룹마다 `n ≥ max(MIN_UNITS_FOR_MEAN, SKEW_SAMPLE_FACTOR × 왜도²)`이고(§6.5.3), 미충족이면 `not_testable`이다. 연속형·비율 Primary의 표본 크기는 기준값 μ와 단위별 표준편차 σ로 정규 근사 공식으로 계산한다(§6.2.1). 판단 규칙(§6.7)은 outcome만 보므로 그대로다 | 사용자 결정 (2026-11-11): 기준 문서 변경 승인, 범위는 "Primary까지", 비율 지표 "함께 넣기"와 "비율도 Primary까지". 매출처럼 0/1이 아닌 지표가 실제 업무에서 많다. 치우친 값(매출의 큰 손 몇 명)이 평균을 좌우하면 정규 근사가 틀리므로 Cochran(1977)의 기준(표본 > 25 × 왜도²)으로 막고, 막히면 다른 검정으로 바꾸지 않고 판단을 보류한다(D-27과 같은 태도) |
| D-57 | 과거 데이터로 기준값 계산 | 새 명령 `expcopilot baseline PAST.csv --spec SPEC`이 실험 전 기간의 배정 단위별 CSV(ID와 Primary 지표 열)에서 코드로 기준값을 계산해 draft spec의 입력으로 기록한다: 이항은 전환율, 연속형은 평균·표준편차·왜도, 비율은 비·선형화 표준편차(delta method)·왜도. 출처는 새 `Source.DATA`("과거 데이터")이고 근거에는 파일 이름·SHA-256 앞 12자·단위 수를 적으며, spec의 `baseline_data`에 파일 기록(경로, SHA-256, 행 수, 인코딩)을 남긴다. 결측·숫자가 아닌 값·ID 중복은 기록하지 않고 오류로 끝낸다(CLAUDE.md 규칙 15). 확정된 spec은 바꾸지 않는다. 과거 데이터는 LLM에 보내지 않는다. 사용자가 말한 평균·표준편차(evidence 검증)도 그대로 받는다 | 사용자 결정 (2026-11-11, "과거 데이터 CSV에서 계산"). 대부분의 사용자는 표준편차를 모르고, 비율 지표의 분산·공분산은 사람이 말할 수 없는 값이다. 숫자를 LLM이 아니라 코드가 데이터에서 만들게 해 CLAUDE.md 규칙 2를 지킨다 |
| D-58 | 연속형 지표의 집계형 입력 | 집계형 CSV에서 연속형 지표는 `<열>_mean`, `<열>_sd`(필수), `<열>_skew`(선택) 열로 받는다. 왜도 열이 있으면 근사 조건을 데이터로 확인하고, 없으면 그 지표의 치우침을 묻는 사용자 확인 항목 U06을 더한다. 비율 지표는 단위별 분자·분모 쌍이 있어야 분산을 추정할 수 있어 집계형으로 받지 않는다(Q01 실패와 안내) | 사용자 결정 (2026-11-11, "평균·표준편차 열도 받기"). 왜도는 SQL로 계산할 수 있지만 모든 DB에 함수가 있지는 않아 선택으로 둔다 |
| D-59 | 데이터 출처 인용과 지표·열 이름 형식 | 설계 도구가 저장하기 전에 코드가 확인한다. (1) `assignment_source`·`Metric.data_source`는 사용자 메시지에 있는 문구여야 한다(evidence와 같은 정규화: 전각→반각, 대소문자, 공백). 아니면 그 필드를 거부하고 "사용자가 말한 기록 위치를 그 말대로 인용하고, 말하지 않았으면 물어보라"는 이유를 돌려준다. (2) 지표 `name`은 영문 snake_case(`^[a-z][a-z0-9_]*$`, 40자 이하)다. (3) `column`·`denominator_column`은 사용자 메시지에 있는 문구이거나, 공백·기호 없는 이름(글자·숫자·`_`)이어야 한다. 손으로 쓴 spec에는 도구 검사가 없으므로, 이름이나 열에 공백·기호가 있으면 경고한다(D024) | 사용자 결정 (2026-11-12, "보완해줘"). 2026-11-11~12 실제 모델 시험에서 모델이 사용자가 말하기 전에 출처를 지어내 적고("주문 데이터베이스", "미정"), 지표·열 이름을 한글과 공백·괄호로 지어("개설 여부 (공방별 0/1)") 설계서의 CSV 첫 줄이 어색해졌다. 프롬프트를 고친 뒤에도 출처를 먼저 적는 일이 남아, 숫자처럼 코드가 확인한다(CLAUDE.md 규칙 2와 같은 방식) |
| D-60 | 큰 CSV의 메모리와 시간 | 판단과 결과는 그대로 두고 읽기·검사만 바꾼다. (1) 파일을 통째로 바이트로 읽고 다시 문자열로 디코딩하지 않는다. pandas가 파일에서 인코딩대로 직접 읽고(`utf-8-sig` 실패 시 `cp949` 재시도는 그대로), SHA-256은 `hashlib.file_digest`로 파일을 흘려 읽으며 계산한다. (2) 설계에 필요한 열만 읽는다(`data.needed_columns`: ID·변형·`users`, 지표 열, 집계형 연속형 열. 형식 판별은 머리줄 전체로 한다). (3) 같은 그룹 안의 중복(Q05)과 교차 배정(Q06)은 ID 열 한 번의 중복 표시로 후보를 고른 뒤 그 안에서만 나눈다. 그룹별 ID 집합을 만들지 않는다. (4) 0/1 값 검사와 전환 세기는 열의 고유값으로 한다. 새 의존성은 없다 | 사용자 결정 (2026-11-12, "큰 CSV 메모리 줄이기 진행"). 2026-11-12 측정(300만 행 51MB, pandas 3.1, pyarrow 없음): 읽기 최대 0.60GB, 검사 0.65GB·12초, 분석 0.50GB. 원본 바이트·디코딩 사본과 ID 집합이 최대치를 키웠다 |
| D-61 | DB에서 데이터 가져오기 (v0.4, 기준 문서 1.5) | 새 명령 `expcopilot fetch --spec SPEC [--sql FILE]`이 SQLAlchemy로 환경 변수 `EXPCOPILOT_DB_URL`의 DB에 접속해 SQL 파일을 한 번 실행하고, 행을 `FETCH_CHUNK_ROWS`씩 받아 `<실험>/data/<SQL 이름>-<SHA-256 앞 8자>.csv`로 쓴다. 같은 이름의 `.fetch.json`에 쿼리 원문, 쿼리 SHA-256, 실행 시각, 비밀번호를 가린 연결 정보, 행 수를 남긴다. SQL 기본 위치는 확정된 설계면 `queries/results.sql`(실험 결과), 초안이면 `queries/baseline.sql`(과거 데이터)이고, 가져온 뒤는 `analyze`·`baseline`과 같다(리포트의 재현 정보에 쿼리 기록). 확정된 설계를 "확정 시각 + 권장 기간"보다 먼저 가져오면 peeking 경고를 낸다(그 사본의 분석은 V03으로 보류, D-62). 연결은 커밋하지 않고 닫는다(쓰기 쿼리는 되돌리지만 DB에 따라 바로 반영될 수 있어 읽기 전용 계정을 권한다). 값은 그대로 글자로 쓰고 NULL은 빈칸이다(Q02가 알린다). 화면은 실험 폴더의 SQL 파일만 보여 주고 실행한다. SQLAlchemy는 선택 의존성(`[db]`)이고 드라이버는 사용자가 설치한다 | 사용자 결정 (2026-11-12): 기준 문서 변경 승인, SQLAlchemy 연결 URL, CLI와 화면 모두, 실험 결과와 과거 데이터 모두. 오픈소스로 여러 DB를 지원하려면 DB마다 연결을 만드는 대신 SQLAlchemy 방언에 맡긴다. `text()`는 `:이름`을 바인드 변수로 읽어 `::date` 같은 SQL을 깨뜨리므로 `exec_driver_sql`로 원문을 보낸다 |
| D-62 | 권장 기간 전에 가져온 결과는 판단 보류 | DB에서 가져온 사본(`.fetch.json`이 있는 입력)이면 데이터로 확인하는 항목 V03을 더한다: 가져온 시각 ≥ 설계 확정 시각 + 권장 기간(spec의 `recommended_days`, 없으면 U01처럼 `MIN_DURATION_DAYS`). 실패하면 미완료라 사용자 답과 상관없이 `HOLD`이고, 근거와 다음 행동(권장 기간이 지난 뒤 다시 가져와 분석, peeking)을 넣는다. 데이터 품질 검사가 실패해도 V03은 데이터를 읽지 않으므로 검사한다. 확정 시각이 없는 spec은 `skipped`다. 직접 올린 CSV에는 가져온 시각이 없어 V03이 없고 U01(사용자 진술)만 남는다. `fetch`의 peeking 경고는 같은 기준을 쓰고, 분석이 V03으로 보류된다고 알린다 | 사용자 결정 (2026-11-12, "권장안대로"). 실험은 확정한 뒤에 시작하므로, 확정 5일 뒤에 가져온 데이터는 5일보다 길게 운영됐을 수 없다. 이 기록과 U01 "예"가 어긋나면 데이터로 확인한 사실을 따른다(CLAUDE.md 규칙 5·6). 실패는 무효가 아니라 미완료다: 실험이 아직 진행 중일 수 있어 기간을 채운 뒤 다시 가져오면 된다(V02와 같다). 실험을 먼저 돌리고 설계를 나중에 확정했다면 잘못 보류되지만, 설계를 데이터보다 먼저 확정하는 것이 이 도구의 전제다 |

### 0.2 사용자 확인이 필요한 결정

아래는 제안안을 기본 가정으로 두고 문서를 작성했다. 다르게 정하면 해당 부분만 고치면 된다.

| ID | 질문 | 제안 (기본 가정) |
|---|---|---|
| O-1 | 주당 투입 시간 | 주 5일, 하루 5~6시간 수준을 가정한다. 주 10~15시간이면 §12.5의 Must 범위만 목표로 한다 |
| O-2 | 언어 정책 | 코드·식별자·CLI 메시지·README·리포트 고정 문구는 영어, `README.ko.md`를 따로 둔다. 대화와 LLM 해석은 사용자 언어를 따른다. 한국어 리포트 템플릿은 Could. **2026-11-07 D-41로 바뀜:** 출력 문구는 요청 언어(영어·한국어)를 따른다. 코드·식별자·README는 그대로 |
| O-6 | 배포 경로 | v0.1은 `uv tool install git+https://github.com/<owner>/experiment-copilot`와 저장소 clone 후 `uv run`을 기준으로 한다. PyPI 배포는 Could |

### 0.3 4주 타당성 요약

- **판단: 조건부 가능.** 주 5일 기준 20 작업일 = Must 17.5일 + Should 0.5일(W1-4) + 버퍼 2일(W1 1일, W4 1일)이다. 나머지 Should(약 1일)는 버퍼가 남을 때만 한다(§12.5).
- **위험한 구간은 두 곳이다.**
  - 2주 차(Agent): 프롬프트 튜닝은 추정이 어렵다. M1 체크포인트와 위저드 폴백(§12.5)으로 대응한다.
  - 3주 차: Must만으로 5일이 차서 버퍼가 없다. W1 버퍼로 W3-1을 앞당길 수 있고, Should는 3주 차에서 먼저 뺀다.
- **원래 요구사항에서 축소한 점:** 단측 검정 제외(D-07), Agent는 `design`에만 사용(D-02), 연속형 Secondary·Guardrail은 기록만(D-09), 다중 비교 보정 없음(D-08, D-22), 사전 설계 없는 분석 제외(D-25), 소표본 정확 검정 제외(D-27), 리포트는 Markdown만, PyPI 배포는 선택.
- **축소하지 않은 점:** 통계적 정확성 검증(참조값·교차 검증·시뮬레이션), 데이터 품질 검사, 판단 3층 구조와 단정 금지 규칙.

---

## 1. 아키텍처

### 1.1 개요

- 단일 Python 패키지, 단일 프로세스 CLI다. 서버, DB, 백그라운드 작업이 없다.
- 세 층으로 나뉜다.
  - **CLI 층** (`cli.py`): 인자 파싱, 출력, 종료 코드
  - **Core 층** (결정론적, LLM 없음): 데이터 모델, 통계, 설계 검증, 데이터 로딩·품질, 분석, 리포트 렌더링, 저장
  - **LLM 층** (`agent/`): 설계 대화 루프, 결과 해석
- 의존 방향은 `cli → agent → core`, `cli → core`뿐이다. Core는 `agent/`와 `openai`를 import하지 않는다.

```text
┌──────────────────────────── CLI (Typer + Rich) ────────────────────────────┐
│  sample-size        validate         design (대화형)          analyze       │
└──────┬─────────────────┬─────────────────┬─────────────────────────┬───────┘
       │                 │                 │                         │
       │                 │       ┌─────────▼─────────┐      ┌────────▼───────┐
       │                 │       │ agent/design_agent│      │ agent/interpret│
       │                 │       │  loop + 5 tools   │      │  (해석 1회 호출) │
       │                 │       └─────────┬─────────┘      └────────┬───────┘
       │                 │                 │   ▲ OpenAI SDK (LLM 경계)  │
       ▼                 ▼                 ▼                         ▼
┌──────────────────────── Core (결정론적, 네트워크·LLM 없음) ──────────────────┐
│ models · config · stats · design · data · analysis · report · storage       │
└──────────────────────────────────────────────────────────────────────────────┘
                                   │
                          experiments/<id>/*.json, *.md
```

### 1.2 데이터 흐름

**설계 (`design`)**

```text
사용자 요청 → design_agent 루프 → LLM이 도구 호출
  → tools 핸들러가 spec 갱신 (수치는 evidence 검증 통과 시에만)
  → design.recompute(spec)   # 파생값(목표 전환율, 표본, 기간, 종료 기준) 재계산
  → design.validate_design(spec)
  → draft 저장 → 도구 결과(누락 항목, 계획, 검증 이슈)를 LLM에 반환
  → finalize_design → ERROR가 없으면 CLI가 요약을 보여 주고 사용자 확인(y/N)
  → status=designed, spec.json + design.md 저장
```

**분석 (`analyze`)**

```text
spec.json(designed) + CSV → data.load (인코딩·형식·컬럼 매핑) → data.check_quality (Q01~Q07)
  → [품질 FAIL이 없으면] 지표별 검정 → ① 통계 결과
  → SRM(V01)·계획 표본(V02) 검사 + CLI의 사용자 확인 질문(U01~U04) → ② 실험 타당성
  → 판단 규칙(§6.7.3) → ③ 의사결정 가이드
  → AnalysisResult → report.render_report (결정론적 섹션)
  → [--no-llm이 아니고 키가 있으면] interpret: 해석 생성 → 판단 일치·숫자 금지 검사
  → analysis.json + report.md 저장
```

### 1.3 LLM 경계

| LLM이 할 수 있는 것 | LLM이 할 수 없는 것 |
|---|---|
| spec의 텍스트 필드(제목, 가설, 변형 설명, 지표 정의) 작성 | 계산 도구에 숫자 전달 (계산 도구는 인자가 없다) |
| 지표 추천과 역할·유형 분류 | 파생값(목표 전환율, 표본 크기, 기간)과 분석 판단(통계 결과·실험 타당성·의사결정 가이드) 쓰기 |
| 사용자 발화를 인용해 수치 기록 요청 | 인용 없이 수치 기록, 기본값(α·검정력 등) 변경 |
| 다음에 호출할 도구 선택, 사용자에게 질문 | 사용자 확인 없이 설계 확정, 분석 시 사용자 확인 질문에 대신 답하기 |
| 판단 범위 안에서 결과 해석·한계·다음 행동을 숫자 없이 작성 | 판단 변경, 해석에 숫자 쓰기, 원시 데이터 열람 |

---

## 2. 저장소 구조와 모듈 책임

### 2.1 디렉터리 구조

```text
experiment-copilot/           # 저장소 루트 (GitHub 저장소 이름, D-28)
├── pyproject.toml            # uv 관리, 엔트리포인트 expcopilot
├── uv.lock
├── README.md / README.ko.md / LICENSE / CHANGELOG.md / CONTRIBUTING.md
├── CLAUDE.md
├── .github/workflows/ci.yml  # Ubuntu + Windows, ruff + pytest
├── docs/
│   ├── PROJECT_OVERVIEW.md
│   └── IMPLEMENTATION_PLAN.md
├── src/experiment_copilot/
│   ├── __init__.py           # __version__
│   ├── cli.py
│   ├── cli_sample_size.py    # sample-size 명령 (P2에서 cli.py에서 나눔)
│   ├── cli_design.py         # design 명령 (W3-8에서 cli.py에서 나눔), DesignFiles
│   ├── cli_ui.py             # ui 명령: 로컬 화면 서버와 API 경로 (D-51)
│   ├── cli_ui_design.py      # 화면의 설계 대화 스레드와 확인 문장 (UI-2에서 cli_ui.py가 400줄을 넘어 나눔)
│   ├── cli_ui_analysis.py    # 화면의 데이터 받기와 분석, 과거 데이터 기준값 (D-52, D-57)
│   ├── cli_ui_strings.py     # 화면 문구 (cli_ui.py가 400줄을 넘어 나눔)
│   ├── markdown_html.py      # 설계서·대화 기록 Markdown → 안전한 HTML (D-51)
│   ├── web/                  # 로컬 화면의 index.html, app.js, style.css (D-51)
│   ├── cli_analyze.py        # analyze 명령
│   ├── cli_baseline.py       # baseline 명령: 과거 데이터로 기준값 (D-57)
│   ├── cli_fetch.py          # fetch 명령: DB에서 결과·과거 데이터 가져오기 (D-61)
│   ├── config.py
│   ├── models.py
│   ├── stats.py
│   ├── stats_means.py        # 연속형·비율 지표의 검정·표본 크기 (D-56, stats.py가 410줄이라 따로 둠)
│   ├── design.py
│   ├── validation.py         # 설계 검증 규칙 D001~D021 (2026-11-10 design.py에서 나눔)
│   ├── data.py
│   ├── data_totals.py        # 집계형 CSV의 검사와 그룹 값 (D-53, D-58, data.py가 400줄을 넘을 때 나눔)
│   ├── analysis.py
│   ├── checks.py             # 확인 항목·질문 문구와 Check (2026-11-10 analysis.py에서 나눔)
│   ├── report.py
│   ├── design_report.py      # design.md (결과 데이터 준비 섹션을 더하며 report.py에서 나눔, D-55)
│   ├── design_data.py        # design.md의 결과 데이터 준비 섹션 (연속형·비율 열을 더하며 나눔, D-56)
│   ├── past_data.py          # 과거 데이터의 기준값 계산과 기록 (D-57)
│   ├── fetch.py              # SQL 파일 실행, CSV 사본과 쿼리 기록 (D-61)
│   ├── analysis_report.py    # report.md (W3-6에서 report.py가 400줄을 넘어 나눔)
│   ├── report_results.py     # report.md의 통계 결과 섹션 (2026-11-10 analysis_report.py에서 나눔)
│   ├── interim.py            # 판단 보류 때 현재까지의 방향 문장 (D-42)
│   ├── storage.py
│   ├── text.py               # 출력 언어와 tr() (D-41)
│   ├── text_ko.py            # 한국어 사전: 영어 문장 → 한국어 문장
│   └── agent/
│       ├── __init__.py
│       ├── client.py
│       ├── prompts.py
│       ├── tools.py
│       ├── tool_types.py     # 도구 인자 모델과 ToolOutcome (2026-11-10 tools.py에서 나눔)
│       ├── compute_tools.py  # 표를 계산하는 도구 mde_tradeoff·feasibility (2026-11-10 tools.py에서 나눔)
│       ├── evidence.py       # evidence 검증 (P4에서 tools.py가 400줄을 넘어 나눔)
│       ├── tables.py         # 사용자에게 바로 보여 줄 코드 계산 표 (D-45)
│       ├── design_agent.py
│       └── interpret.py
├── tests/
│   ├── conftest.py
│   ├── fakes.py              # FakeLLMClient: 스크립트된 응답 재생
│   ├── golden/               # Markdown 스냅샷
│   └── test_*.py
└── examples/
    ├── generate_data.py      # 고정 seed 합성 데이터 생성
    └── signup-button/        # 예제 spec, CSV, 산출물
```

### 2.2 모듈 책임

| 모듈 | 책임 | 하지 않는 것 |
|---|---|---|
| `cli.py` | Typer 앱, `sample-size`·`validate` 명령, 공통 출력·오류 도우미(예외 → 메시지·종료 코드) | 계산, 비즈니스 규칙 |
| `cli_sample_size.py`, `cli_design.py`, `cli_analyze.py` | `sample-size`·`design`·`analyze` 명령, 사용자 확인 질문 입력 받기. `cli.py`가 400줄을 넘어 W3-8(`design`·`analyze`)과 P2(`sample-size`)에서 나눴다(§2.3 규칙 5). `cli_design.DesignFiles`는 설계 대화 하나의 저장(폴더, `spec.json`, `design.md`)과 `conversation.md` 기록을 맡고 `ui`도 같이 쓴다(D-51) | 계산, 비즈니스 규칙 |
| `cli_ui.py` | `ui` 명령, 로컬 HTTP 서버(§4.5)와 API 경로, 실험 목록·보기, 화면 문구 | 계산, 판단, 렌더링 규칙 |
| `cli_ui_design.py` | 화면의 설계 대화 하나(스레드, 이벤트, `Session` 콜백)와 확인 카드 문장(`confirm_facts`), 화면 모듈이 같이 쓰는 `ApiError`. UI-2를 시작할 때 `cli_ui.py`가 556줄이라 나눴다(§2.3 규칙 5). 에이전트를 부르므로 `cli_` 이름이다(§2.3 규칙 3) | 계산, 판단 |
| `cli_ui_analysis.py` | 화면의 분석(D-52): 받은 CSV의 사본 저장, 품질 검사와 확인 질문, 분석·해석·저장, 과거 데이터의 기준값(D-57), DB에서 가져오기(`query_view`·`fetched`, D-61). 저장과 요약 문장은 `cli_analyze`·`cli_baseline`의 함수를 같이 쓴다 | 계산, 판단 |
| `cli_ui_strings.py` | 화면 문구(영어 문장 목록). `cli_ui.py`가 400줄을 넘어 나눴다 | 로직 |
| `markdown_html.py` | 이 도구가 쓰는 Markdown(제목, 문단, 목록, 표, 인용, 코드 블록, 굵게·기울임·코드)을 HTML로. 모든 글자를 먼저 이스케이프한다 | 일반 Markdown 전체 지원 |
| `web/` | 화면의 정적 파일. 서버 API만 부르고 계산하지 않는다 | 계산, 판단 |
| `config.py` | 기본값·임계값 상수(§6.8), 환경 변수 읽기 | 설정 파일, 설정 프레임워크 |
| `models.py` | Pydantic 모델 (ExperimentSpec, 계산·분석 결과 모델) | 계산 로직 |
| `stats.py` | 순수 통계 함수: 표본 크기, 기간, MDE 표, z-검정, 신뢰구간, SRM, 근사 조건 | I/O, spec 접근, LLM |
| `stats_means.py` | 연속형·비율 지표의 순수 통계 함수(D-56): 단위별 값·분자분모에서 그룹 통계(평균·표준편차·왜도, 선형화), Welch 검정, delta method 검정, 로그 척도 상대 신뢰구간, 근사 조건, 표본 크기, 최소 감지 효과, MDE 표, 실현 가능성. `stats.py`의 `outcome`·`worst_case_degradation`·`duration`·`feasibility_horizons`를 같이 쓴다 | I/O, spec 접근, LLM |
| `design.py` | `recompute(spec)`(파생값 재계산), `validate_design(spec)`(§7 규칙을 입력에서 계산한 계획과 함께 실행), `primary_metric(spec)`, `missing_inputs(inputs)` | LLM 호출, 파일 저장 |
| `validation.py` | §7 설계 검증 규칙을 묶음별 함수로(변형, 지표, 입력, 계획, 맥락), `out_of_range(field, value)`(입력 허용 범위, 도구와 공유). `design.py`가 455줄이 되어 2026-11-10에 나눴다(§2.3 규칙 5) | 계획 계산, LLM 호출 |
| `data.py` | CSV 로딩(인코딩, 형식 판별, 컬럼 매핑), 품질 검사(§8), 그룹별 집계, 지표 유형별 그룹 값(`metric_groups`, D-56) | 통계 검정 |
| `data_totals.py` | 집계형 CSV의 품질 검사(Q01·Q03·Q04·Q07, 연속형 `_mean`·`_sd`·`_skew`, 비율 거부)와 그룹 값. 연속형 집계형(D-58)을 더하며 `data.py`에서 나눴다 | 통계 검정 |
| `analysis.py` | 통계 결과 → 실험 타당성 → 의사결정 가이드(§6.7), 판단 표시 문구·기본 다음 행동 문구의 정본, `AnalysisResult` 생성 | 렌더링, 입력 받기, LLM |
| `checks.py` | 확인 항목(Q01~Q07, V01, V02, DB에서 가져온 결과의 V03(D-62), N01~N06)과 사용자 확인 질문(U01~U05, U05는 집계형 입력만) 문구의 정본(`design.md`와 `analyze`가 같이 쓴다), 확인 결과 `Check` 만들기와 타당성 상태, 권장 기간 전인지(`too_early`, `fetch`의 경고와 V03이 같이 쓴다). `analysis.py`가 455줄이 되어 2026-11-10에 나눴다 | 판단, 입력 받기 |
| `report.py` | 숫자 서식(§10.3), 두 문서가 함께 쓰는 Markdown 도우미 | 계산, LLM |
| `design_report.py` | `design.md` 렌더링(Python 문자열 템플릿, §10.1). `report.py`가 384줄이라 결과 데이터 준비 섹션(D-55)을 더하며 나눴다(§2.3 규칙 5) | 계산, LLM |
| `design_data.py` | `design.md`의 결과 데이터 준비 섹션: 기록 표, 지표 유형별 CSV 열, 집계형 대안, U05·U06 줄. 연속형·비율 열(D-56)을 더하며 `design_report.py`에서 나눴다 | 계산, LLM |
| `past_data.py` | 과거 데이터(배정 단위 하나당 한 행)에서 Primary 지표의 기준값 계산(`summarize`, 문제는 모두 모아 `DataError`)과 spec 기록(`record`, `Source.DATA`, `baseline_data`, 다시 계산) (D-57) | LLM 호출, 파일 저장 |
| `cli_baseline.py` | `baseline` 명령: 초안 spec만 받고, 계산 결과를 "코드 계산" 표로 보여 주고, `spec.json`·`design.md`를 저장 | 계산 |
| `fetch.py` | DB에서 가져오기(D-61): 기본 SQL 위치(`default_sql`), 연결 URL 읽기·가리기(`database_url`, `redacted`), SQL 파일을 한 번 실행해 행을 조금씩 CSV 사본에 쓰고 `.fetch.json`을 남기기(`fetch`), peeking 경고(`early_warning`). SQLAlchemy는 실행할 때만 불러온다 | 품질 검사, 분석, LLM |
| `cli_fetch.py` | `fetch` 명령: 옵션을 읽고, 저장한 행 수·위치, peeking 경고, 다음 명령(`analyze`·`baseline`)을 출력 | 계산 |
| `analysis_report.py` | `report.md` 렌더링, 표현 규칙(§10.4) | 계산, LLM |
| `report_results.py` | `report.md`의 통계 결과 섹션: 그룹 크기와 배정 비율 검사 문장, 역할별 지표 표, 가정한 기준 비율 비교(D-50). `analysis_report.py`가 458줄이 되어 2026-11-10에 나눴다 | 계산, LLM |
| `interim.py` | 판단 보류 때 "현재까지의 방향 (결론 아님)" 문장(리포트 항목·요약 한 줄·터미널 한 줄, D-42). `analysis_report.py`가 400줄이라 따로 둔다 | 판단, 계산 |
| `storage.py` | 실험 디렉터리 경로, JSON·MD 읽기/쓰기, 입력 파일 SHA-256 | 데이터 해석 |
| `text.py` | 출력 언어 정하기(`language`: 요청에 한글이 있으면 `ko`, `env_language`: `EXPCOPILOT_LANG`), `tr(lang, 문장, **값)`(D-41) | 문구 내용, 언어 감지 라이브러리 |
| `text_ko.py` | 한국어 사전 `KO`(영어 문장 → 한국어 문장, 자리표시자는 같게) | 로직 |
| `agent/client.py` | OpenAI SDK 얇은 래퍼 `complete(messages, tools, tool_choice)`, 응답을 내부 타입으로 변환, API 오류 매핑 | 프로바이더 추상화 계층 |
| `agent/prompts.py` | 설계·해석 시스템 프롬프트 문자열 | 로직 |
| `agent/tools.py` | 도구 목록과 JSON Schema(인자 모델에서 생성), `execute`, spec을 바꾸는 도구와 `finalize_design`·`pause_design` 핸들러 | 대화 흐름 제어 |
| `agent/tool_types.py` | 도구 인자 모델(Pydantic, 알 수 없는 필드 거부)과 도구 반환값 `ToolOutcome`. `tools.py`가 515줄이 되어 2026-11-10에 나눴다 | 도구 실행 |
| `agent/compute_tools.py` | 표를 계산하는 도구 `mde_tradeoff`·`feasibility`(인자 없음, spec을 바꾸지 않음). 같은 때 `tools.py`에서 나눴다 | spec 변경 |
| `agent/evidence.py` | evidence 검증(§5.3)과 자유 텍스트의 숫자 검사. P4에서 `tools.py`가 566줄이 되어 나눴다(§2.3 규칙 5) | 도구 실행 |
| `agent/tables.py` | 도구가 사용자에게 바로 보여 줄 코드 계산 표(계획, MDE 후보, 실현 가능성)를 요청 언어 문자열로 만든다(D-45). 화면 출력은 CLI가 한다 | 계산, Rich 출력 |
| `agent/design_agent.py` | 대화 루프, 반복 한도, draft 저장·재개, 확정 단계 연결, 답변 문자 검사(D-46) | 통계 계산 |
| `agent/interpret.py` | 해석 호출, 출력 스키마 검증, 판단 일치·숫자 금지 검사(§5.6) | 판단 결정 |

기본 다음 행동 문구는 `Decision.next_actions`(§3.3)에 담겨 `analysis.json`에도 남아야 해서 `analysis.py`에 둔다(W3-5). `analysis_report.py`가 `analysis.py`를 import하므로 반대로 두면 순환 import가 된다.

Core 안의 import 방향은 `design` → `validation` → `report`, `design_report` → `report`·`checks`, `analysis` → `checks`, `analysis_report` → `analysis`·`report_results`·`report`, `report_results` → `report`다. `design`·`validation`이 `report`의 숫자 서식을 쓰므로 `report`·`design_report`와 `checks`는 `design`·`validation`·`analysis`를 import하지 않는다(하면 순환한다).

### 2.3 의존성 규칙

1. `stats.py`는 프로젝트 모듈 중 `models.py`와 `config.py`만, `stats_means.py`는 거기에 `stats.py`만 더해 import한다.
2. `openai`는 `agent/client.py`에서만 import한다.
3. Core 모듈(`models`, `config`, `stats`, `design`, `validation`, `data`, `analysis`, `checks`, `report`, `design_report`, `analysis_report`, `report_results`, `interim`, `markdown_html`, `storage`, `text`, `text_ko`)은 `agent/`를 import하지 않는다.
4. 테스트용 가짜 LLM은 `tests/fakes.py`에 둔다. 제품 코드에는 `complete()` 함수 하나의 경계만 둔다(테스트 seam이지 프로바이더 추상화가 아니다).
5. 모듈이 약 400줄을 넘으면 그때 나눈다. 미리 쪼개지 않는다.

1~3은 `tests/test_architecture.py`가 소스 파일을 읽어 검사한다.

---

## 3. 데이터 모델

### 3.1 원칙

- `spec.json`이 설계의 단일 진실 원천이다. `design.md`는 spec을 렌더링한 결과이며 직접 고치지 않는다.
- 필드는 세 종류다.
  - **입력값:** 출처(`Sourced`)를 함께 기록한다.
  - **텍스트:** LLM이 제안하고 사용자가 확정 단계에서 검토한다.
  - **파생값:** 코드가 계산하며 직접 수정하지 않는다. 입력이 바뀔 때마다 `design.recompute()`가 다시 계산하므로 spec 안에서 입력과 결과가 어긋날 수 없다.
- `schema_version`으로 형식을 관리한다. v0.1은 마이그레이션 코드를 두지 않고, 버전이 다르면 명확한 오류를 낸다.
- 모델은 타입만 검사한다. 값의 범위는 §7 설계 검증이 이슈로 보고한다. 그래서 직접 작성한 spec에 잘못된 값이 있어도 불러와서 무엇이 잘못됐는지 설명할 수 있다.
- 모든 모델은 알 수 없는 필드를 거부한다(직접 작성한 spec의 오타 발견). 시각은 시간대가 있는 값만 받는다.

### 3.2 ExperimentSpec

아래는 구조를 보여 주는 의사 코드다. 필드명과 타입은 구현 시 이 구조를 따른다.

```python
class Source(StrEnum):
    USER = "user"          # 사용자 발화(Agent) 또는 사용자가 작성한 값(CLI 옵션, 수동 spec)
    DEFAULT = "default"    # config.py의 시스템 기본값
    ASSUMED = "assumed"    # 사용자가 가정이라고 말한 기준 비율 (D-49)
    DATA = "data"          # 과거 데이터에서 코드가 계산한 값 (`expcopilot baseline`, D-57)

class Sourced(BaseModel, Generic[T]):
    value: T
    source: Source
    evidence: str | None   # USER: 사용자 발화 원문 인용 또는 "CLI --baseline" 등

class Variant(BaseModel):
    key: str               # CSV의 variant 값과 같아야 함 (예: "A", "B")
    role: Literal["control", "treatment"]
    description: str

class Metric(BaseModel):
    name: str              # 예: "signup" (영문 snake_case)
    role: Literal["primary", "secondary", "guardrail"]
    type: Literal["binary", "continuous", "ratio", "unsupported"]
                           # binary = 단위별 0/1, continuous = 단위별 숫자의 평균,
                           # ratio = 단위별 분자 합계 ÷ 분모 합계 (D-56)
    definition: str        # 예: "가입 페이지 방문 사용자 중 가입을 완료한 사용자 비율"
    desired_direction: Literal["increase", "decrease"]
    column: str | None     # CSV 컬럼명(비율은 분자). None이면 name과 같다고 본다
    denominator_column: str | None  # 비율 지표의 분모 열 (D-56)
    data_source: str | None  # 이 값이 기록되는 곳, 사용자의 말 (예: "CRM 통화 기록", D-55)
    note: str | None       # unsupported 사유, 수동 확인 방법 등

class Hypothesis(BaseModel):
    change: str            # 무엇을 바꾸는가
    population: str        # 실험 대상
    exposure_trigger: str  # 언제부터 실험에 포함되는가 (예: 가입 페이지 첫 방문)
    expected_effect: str
    null_hypothesis: str
    alternative_hypothesis: str   # v0.1은 양측

class DesignInputs(BaseModel):
    baseline_rate: Sourced[float] | None    # 이항 Primary
    baseline_mean: Sourced[float] | None    # 연속형·비율 Primary의 기준 평균(또는 비), D-56
    baseline_sd: Sourced[float] | None      # 단위별 표준편차(비율은 선형화 값의)
    baseline_skewness: Sourced[float] | None  # 과거 데이터에서만 (D-57)
    mde: Sourced[float] | None
    mde_type: Sourced[Literal["relative", "absolute"]] | None
    alpha: Sourced[float]                   # 기본 0.05, source=default
    power: Sourced[float]                   # 기본 0.80
    treatment_share: Sourced[float]         # 기본 0.5
    daily_eligible_users: Sourced[int] | None
    traffic_fraction: Sourced[float]        # 기본 1.0

class SampleSizePlan(BaseModel):            # 파생값 — recompute()만 쓴다
    method: str            # "two-sided two-proportion z-test, unpooled variance"
    p_control: float
    p_treatment: float
    absolute_effect: float
    relative_effect: float
    n_control: int
    n_treatment: int
    n_total: int
    required_days: int | None               # 신규 대상 수(하루·주·월)가 없으면 None
    recommended_days: int | None
    stopping_rule: str
    assumptions: list[str]
    computed_with: str     # "experiment-copilot 0.1.0"

class ValidationIssue(BaseModel):
    code: str              # "D001" … (§7)
    severity: Literal["error", "warning", "info"]
    message: str
    field: str | None

class ExperimentSpec(BaseModel):
    schema_version: Literal["0.1"]
    id: str                # "20261024-signup-button"
    title: str
    status: Literal["draft", "designed"]
    created_at: datetime
    updated_at: datetime
    confirmed_at: datetime | None
    request: str           # 최초 사용자 요청 원문
    context: ExperimentContext | None       # situation, decision (D-40)
    hypothesis: Hypothesis | None
    variants: list[Variant]
    randomization_unit: str = "user"       # 배정·분석 단위 이름, 예: "고객사" (D-38)
    metrics: list[Metric]
    measurement_window: str | None          # 예: "배정 후 30일" (D-40)
    assignment_source: str | None           # 어느 단위가 어느 그룹인지 기록되는 곳 (D-55)
    inputs: DesignInputs
    baseline_data: BaselineData | None      # 기준값을 계산한 과거 데이터 파일(경로, SHA-256, 행 수, 인코딩), D-57
    plan: SampleSizePlan | None             # 파생
    validation: list[ValidationIssue]       # 파생
    risks: list[str]                        # 위험과 대응 (D-40)
    open_questions: list[str]
    assumptions: list[str]
```

`stats.py`의 결과 모델도 `models.py`에 둔다. `SampleSize`(방법, 목표 전환율, 효과, 그룹별·전체 표본, §6.2)와 `Duration`(일일 실험 유입, 필요·권장 일수, §6.3), `MdeOption`(MDE 트레이드오프 표의 한 행, §6.4)이다. `design.recompute()`가 이 둘과 종료 기준·가정 문구로 `SampleSizePlan`을 만든다.

### 3.3 분석 결과 모델

```python
class GroupStats(BaseModel):
    variant: str
    users: int
    conversions: int
    rate: float

class MetricResult(BaseModel):              # ① 통계 결과 (§6.7.1)
    metric: str
    role: Literal["primary", "secondary", "guardrail"]
    control: GroupStats
    treatment: GroupStats
    abs_diff: float
    abs_ci: tuple[float, float]
    rel_lift: float | None
    rel_ci: tuple[float, float] | None
    z: float | None
    p_value: float | None
    alpha: float
    outcome: Literal["improvement", "degradation", "not_significant", "not_testable"]
    worst_case_degradation: float | None    # Guardrail: 배제할 수 없는 최대 악화 폭 (§6.5)
    method: str

class SRMResult(BaseModel):
    observed: dict[str, int]
    expected_share: dict[str, float]
    chi2: float
    p_value: float
    threshold: float
    detected: bool

class Check(BaseModel):                     # ② 실험 타당성의 확인 항목 (§6.7.2)
    code: str              # "Q01"…"Q07", "V01"…"V03", "U01"…"U06", "N01"…"N06"
    kind: Literal["data", "user", "unverifiable"]
    status: Literal["pass", "fail", "unknown", "skipped", "not_checked"]
                           # data: pass / fail / skipped(집계형 입력)
                           # user: pass(예) / fail(아니요) / unknown(모름)
                           # unverifiable: 항상 not_checked
    effect: Literal["none", "incomplete", "invalid"]   # 이 항목이 타당성 상태에 준 영향
    message: str

class Validity(BaseModel):
    status: Literal["valid", "incomplete", "invalid"]  # 충족 / 미완료 / 무효
    checks: list[Check]

class Decision(BaseModel):                  # ③ 의사결정 가이드 (§6.7.3)
    code: Literal["LAUNCH_CANDIDATE", "NO_CLEAR_BENEFIT", "DO_NOT_LAUNCH", "HOLD"]
    reasons: list[str]
    before_launch: list[str]                # LAUNCH_CANDIDATE일 때 "출시 전 확인 필요" 목록
    next_actions: list[str]                 # §6.7.5 기본 다음 행동
    provisional: Provisional | None = None  # HOLD일 때 현재까지의 방향 (D-42, 숫자 없음)

class Provisional(BaseModel):               # 판단이 아니다. 문장은 리포트가 만든다
    direction: Literal["improvement", "degradation", "unclear"]  # Primary 중간 outcome
    sample_progress: float                  # 계획 표본 대비 실제 수, 두 그룹 중 작은 쪽

class Interpretation(BaseModel):            # LLM 출력 (§5.6 검사를 통과한 경우만 저장)
    summary: str
    interpretation: str
    limitations: list[str]
    next_actions: list[str]
    model: str

class AnalysisResult(BaseModel):
    schema_version: Literal["0.1"]
    spec_id: str
    analyzed_at: datetime
    tool_version: str
    input: InputInfo       # path, sha256, format, encoding, rows
    planned: dict[str, int]                 # spec의 계획 표본 (n_c, n_t)
    srm: SRMResult | None                   # 품질 FAIL이면 None
    metrics: list[MetricResult]             # 품질 FAIL이면 빈 목록
    validity: Validity
    decision: Decision
    interpretation: Interpretation | None   # --no-llm이거나 검사 실패면 None
    assumed_baseline: AssumedBaseline | None  # 기준 비율이 가정값일 때만 (D-50)

class AssumedBaseline(BaseModel):          # 판단이 아니다. 문장은 리포트가 만든다
    assumed_rate: float                     # 설계 때 사용자가 가정한 기준 비율
    observed_rate: float                    # Primary 지표의 대조군 관측 비율
    planned_rate: float                     # 설계의 목표 비율 (plan.p_treatment)
    detectable_rate: float | None           # 관측 비율·실제 그룹 크기로 감지할 수 있던 가장 가까운 비율
```

`GroupStats`, `MetricResult`, `SRMResult`는 통계 함수가 돌려주므로 W3-1에서 만들었고, 나머지는 W3-3~W3-5에서 만들었다. 위 스케치와 달라진 점:

- `InputInfo`는 `path, sha256, format, encoding, rows`이고, `format`은 `"user"`(사용자 단위) 또는 `"aggregated"`(집계형, D-53)다.
- `Check.status`의 `skipped`: data 항목은 앞선 검사가 실패해 돌리지 못한 경우(Q01 실패 시 Q02~Q07, 품질 검사 실패 시 V01·V02)와 집계형 입력에서 확인할 수 없는 Q02·Q05·Q06(D-53), user 항목은 품질 검사 실패로 묻지 않은 경우다.
- `AnalysisResult.interpretation`의 기본값은 `None`이다.
- 연속형·비율 지표(D-56): `GroupStats.rate`는 지표 값(전환율, 단위당 평균, 합계의 비)이고, `conversions`는 이항만 쓴다(그 밖에는 `None`). `sd`·`skewness`는 연속형은 값의, 비율은 선형화 값의 표준편차와 왜도다(집계형에 왜도 열이 없으면 `None`). `MetricResult`에 `type`(기본 `binary`), `t`·`df`(Welch), `units_needed`(근사 조건이 요구하는 그룹당 단위 수)를 더했다. z 검정(이항·비율)은 `z`, Welch는 `t`에 통계량을 둔다.

### 3.4 생명주기

```text
draft ──(ERROR 없음 + 사용자 확인)──► designed
  ▲                                     │
  └── design --spec 으로 이어서 진행      └── analyze (analysis.json, report.md 생성)
```

- `draft`: 설계 진행 중. Agent는 상태를 바꾸는 도구 호출마다 저장한다.
- `designed`: 확정됨. `design` Agent의 확정 단계 또는 `validate --confirm`으로만 바뀐다.
- `analyze`는 `designed` spec만 받는다. `draft`면 분석하지 않고 `validate --confirm`을 안내한다(D-25).

### 3.5 저장 구조

```text
experiments/20261024-signup-button/
├── spec.json        # 정본
├── design.md        # spec 렌더링
├── conversation.md  # design 대화 기록, 사람이 읽는 용도 (D-37)
├── analysis.json    # 마지막 분석 결과 (다시 분석하면 덮어씀)
└── report.md
```

- `id` = `YYYYMMDD-<slug>`. slug는 LLM이 제안하고 `^[a-z0-9-]{3,40}$`로 검증한다. 처음 slug는 `experiment`이고, 형식이 틀린 제안은 거부되어 그대로 남는다. 사용자가 slug를 직접 정하는 옵션은 없다(D-35). 같은 이름의 디렉터리가 있으면 `-2`, `-3`을 붙이고 `id`도 폴더 이름과 같게 맞춘다.
- 폴더는 첫 저장 때 만들고, 그 뒤에는 이름(`id`)을 바꾸지 않는다. 그래서 첫 저장 뒤의 slug 변경은 거부한다(W2-5).
- JSON은 UTF-8, 들여쓰기 2칸, LF 줄바꿈으로 저장한다(OS가 달라도 파일 내용이 같다). `storage.load_spec`·`storage.save_spec`.

---

## 4. CLI 인터페이스

### 4.1 명령 요약

| 명령 | LLM | 설명 |
|---|---|---|
| `expcopilot sample-size` | 불필요 | 표본 크기·기간 계산기 |
| `expcopilot design [REQUEST]` | 필요 | 대화형 실험 설계 → `spec.json`, `design.md` |
| `expcopilot validate SPEC` | 불필요 | 설계 검증·재계산, `--confirm`으로 확정 |
| `expcopilot analyze DATA` | 선택 | 확정된 spec 기반 결과 분석 → `analysis.json`, `report.md` |
| `expcopilot fetch --spec SPEC [--sql FILE]` | 불필요 | DB에서 SQL을 실행해 결과(확정)나 과거 데이터(초안)를 `data/`에 CSV 사본으로 (v0.4, D-61) |
| `expcopilot baseline PAST_DATA --spec SPEC` | 불필요 | 과거 데이터로 초안 설계의 기준값 계산 → `spec.json`, `design.md` (D-57, §8.4) |
| `expcopilot ui` | 설계 대화에 필요, 해석은 선택 | 로컬 화면(브라우저)에서 실험 목록, 설계 대화, 설계서 보기, 결과 분석과 리포트 보기 (v0.2, D-51, D-52) |
| `expcopilot --version` | 불필요 | 버전 출력 |

### 4.2 명령 상세

**`sample-size`**

```text
expcopilot sample-size --baseline 0.10 --mde-rel 0.10 --daily-users 2000

  --baseline FLOAT          대조군 기준 전환율 (0~1, 예: 0.10)   ┐ 하나 필수
  --mean FLOAT --sd FLOAT   연속형·비율 지표의 기준 평균과 단위별 표준편차 (D-56) ┘
  --mde-rel FLOAT           상대 MDE (예: 0.10 = +10%)    ┐ 둘 중 하나 필수
  --mde-abs FLOAT           절대 MDE (예: 0.01 = +1%p)    ┘ (--table이면 생략)
  --alpha FLOAT             [기본 0.05]
  --power FLOAT             [기본 0.80]
  --treatment-share FLOAT   [기본 0.5] 처리군 배정 비율
  --daily-users INT         하루 신규 대상 사용자 수 (주면 기간도 계산)
  --traffic-fraction FLOAT  [기본 1.0] 대상 사용자 중 실험에 포함할 비율
  --decrease                MDE를 감소 방향으로 적용 (낮을수록 좋은 지표, D-32)
  --table                   MDE 후보별 표본·기간 표 출력 (§6.4)
  --json                    JSON 출력
```

출력에는 입력값과 출처(사용자 지정/기본값), 목표 전환율(상대·절대 표현), 그룹별·전체 표본, 필요·권장 기간, 사용한 방법과 가정을 표시한다.

- 출처: 명령줄에서 준 값은 `user`(evidence `CLI --옵션`), 생략한 값은 `default`다. 기본값과 같은 값을 직접 줘도 `user`다.
- `--mde-rel`과 `--mde-abs`는 정확히 하나만 받는다. `--table`은 둘과 함께 쓸 수 없다.
- `--baseline`과 `--mean`·`--sd`는 둘 중 하나만 받는다(`--mean`·`--sd`는 함께). 평균이면 §6.2.1 공식, 표는 `stats_means.mean_mde_tradeoff`이고, `--mde-abs`는 지표 단위다. 둘 다 0보다 커야 한다(D-56).
- 범위: `--power`는 `POWER_RANGE`, `--alpha`는 `ALPHA_RANGE`, 확률 옵션은 (0, 1), `--traffic-fraction`은 (0, 1], `--daily-users`는 1 이상이다. 벗어나면 사용법 오류(종료 코드 2)다. 목표 전환율이 (0, 1)을 벗어나면 입력 오류(종료 코드 1)다.
- `--json` 출력의 키: `inputs`(DesignInputs, 출처 포함), `direction`, `assumptions`, 그리고 `sample_size`·`duration`·`exceeds_max_days` 또는 `--table`이면 `options`.
- 콘솔 출력은 Windows 기본 인코딩에서도 깨지지 않도록 ASCII 문자만 쓴다.

**`design`**

```text
expcopilot design "회원가입 버튼 디자인을 바꾸면 가입 전환율이 오를까?"

  REQUEST                   최초 요청 문장 (생략하면 입력 프롬프트)
  --spec PATH               기존 draft spec에서 이어서 진행
  --out DIR                 [기본 ./experiments]
  --model TEXT              [기본: 환경 변수 EXPCOPILOT_MODEL, 없으면 config 기본 모델]

  대화 중 명령:  /show  현재 spec 요약 출력      /quit  draft 저장 후 종료
```

- `REQUEST`를 생략하면 입력을 받는다. 빈 요청은 입력 오류(종료 코드 1)다.
- 폴더 이름의 slug는 LLM이 정한다(§3.5, D-35).
- API 키가 없으면 대화를 시작하기 전에 LLM 없이 쓸 수 있는 명령을 안내하고 종료 코드 1로 끝낸다. 파일을 만들지 않는다.
- 새 실험은 spec이 처음 바뀔 때 `<out>/<id>/`를 만들고(§3.5), 이후 바뀔 때마다 `spec.json`과 `design.md`를 덮어쓴다. `--spec`이면 그 파일과 같은 폴더에 저장한다. 아무것도 바뀌지 않고 끝나면 파일을 만들지 않는다.
- 대화는 같은 폴더의 `conversation.md`에 덧붙인다(D-37). 실행마다 시작 시각 제목을 달고, 사용자 메시지, 화면에 보인 `Copilot` 메시지, 확정 단계에서 보여 준 설계 화면(요약과 입력 표, 질문의 답 앞), 확인 질문의 답(거절 사유 포함), 끝난 이유를 적는다. 설계 화면은 모델이 대화로 요약을 쓰지 않아도 남아서, 사용자가 무엇에 동의했는지 기록에서 볼 수 있다. 터미널 폭과 관계없이 `TRANSCRIPT_WIDTH` 폭으로 적어 같은 spec이면 같은 기록이 된다. 폴더가 생기기 전의 대화는 들고 있다가 폴더가 생길 때 쓰고, 아무것도 바뀌지 않고 끝나면 쓰지 않는다. `--spec`으로 이어 가면 같은 파일에 덧붙인다.
- 도구가 돌려준 코드 계산 표(MDE 후보, 실현 가능성, 바뀐 계획)는 `Copilot` 메시지와 별도로 "코드 계산: …" 제목의 표로 보여 주고 `conversation.md`에 Markdown 표로 적는다(D-45).
- 확정 단계는 `validate --confirm`과 같은 설계 요약과 입력 표를 보여 주고 `y/N`을 묻는다. 거절하면 바꿀 점을 선택적으로 입력받아 대화를 이어 간다.
- 끝날 때: 확정이면 저장 위치를, `/quit`·입력 끝·Ctrl+C·한도 초과면 draft 위치와 `expcopilot design --spec <path>`를 안내한다. 모델이 `pause_design`으로 멈추면(D-47) 지금까지의 설계 요약(빠진 입력, 미결 질문 포함)을 보여 주고 같은 안내를 한다. 모두 종료 코드 0이다. LLM 오류는 종료 코드 1이며, draft가 있으면 이어 가는 명령을 함께 보여 준다.
- 모델의 답은 서식(Rich markup) 해석 없이 `Copilot > ...`로 그대로 출력한다.

**`validate`**

```text
expcopilot validate experiments/20261024-signup-button/spec.json [--confirm] [--yes]

  --confirm                 ERROR가 없으면 요약을 보여 주고 확인 후 status=designed로 확정,
                            파생값을 다시 계산해 spec.json·design.md 저장
  --yes                     확인 프롬프트 생략 (--confirm과 함께, 스크립트·테스트용)
```

`--confirm` 없이 실행하면 파일을 바꾸지 않고 검증 이슈와 재계산 결과만 출력한다.

- 출력: 계획(그룹별·전체 표본, 필요·권장 기간), 종료 기준, 검증 이슈(error → warning → info 순). 계획을 계산할 수 없으면 그 이유를 이슈로 보여 준다.
- `--confirm`: ERROR가 없을 때만 입력값과 출처(사용자 인용 또는 default)를 보여 주고 확인을 묻는다. 거절하면 파일을 바꾸지 않고 종료 코드 0이다. 확정하면 `status=designed`, `confirmed_at`·`updated_at`을 현재 UTC로 바꾸고 재계산한 spec.json을 저장한다.
- ERROR가 있으면 종료 코드 1이다. `--confirm`과 함께여도 파일을 바꾸지 않는다. `--yes`를 `--confirm` 없이 쓰면 사용법 오류(종료 코드 2)다.
- 읽을 수 없거나 형식이 틀린 파일은 종료 코드 1이며, 문제가 된 필드 경로(예: `inputs.baseline`)를 알려 준다.
- 확정하면 spec.json과 같은 폴더에 `design.md`(§10.1)도 저장한다. 읽기만 하거나, 거절하거나, ERROR가 있으면 만들지 않는다.

**`analyze`**

```text
expcopilot analyze results.csv --spec experiments/20261024-signup-button/spec.json

  DATA                      결과 CSV 경로
  --spec PATH               [필수] 확정된(status=designed) 설계서
  --user-col TEXT           [기본 user_id]
  --variant-col TEXT        [기본 variant]
  --encoding TEXT           [기본: utf-8-sig → cp949 순서로 시도]
  --format [auto|user|aggregated]  [기본 auto] 사용자 단위 또는 집계형 (D-53)
  --no-input                사용자 확인 질문(§6.7.2 (b))을 묻지 않고 모두 "모름"으로 기록
  --no-llm                  LLM 해석 생략
  --out DIR                 [기본: spec이 있는 디렉터리]
```

- `draft` spec이면 분석하지 않고 종료 코드 1과 함께 `validate --confirm`을 안내한다.
- 사용자 확인 질문은 CLI가 고정 문구로 묻는다(LLM을 쓰지 않는다). 표준 입력으로 답을 넘길 수 있다.
- 품질 검사(Q)에서 FAIL이 나면 질문하지 않는다.

구현 세부 (W3-8, `cli_analyze.py`):

- `--format`(D-53): `auto`면 `users` 열이 있고 ID 열(`--user-col`)이 없을 때 집계형, 그 밖에는 사용자 단위로 읽는다. `user`·`aggregated`는 판별하지 않고 그 형식으로 읽는다(열이 없으면 Q01 실패). 집계형이면 질문에 U05가 더해진다. 리포트의 실행 명령에는 `auto`가 아닐 때만 적는다.
- 순서: spec 읽기 → CSV 읽기(인코딩 경고 출력) → 품질 검사 → (통과하면) 질문 → 분석 → (`--no-llm`이 아니면) 해석 → `analysis.json`·`report.md` 저장 → 요약 출력.
- 품질 검사가 FAIL이면 실패한 항목과 사유를 출력하고, Q06이면 교차 배정 ID 예시(최대 `EXAMPLE_VALUES_SHOWN`개)를 터미널에만 보여 준다. 리포트는 그대로 만든다(판단 `HOLD`).
- 질문의 답은 `y`(예), `n`(아니요), `?`(모름)이다(`yes`, `no`, `don't know`와 한국어 `예`·`네`·`아니요`·`아니오`·`모름`도 받는다, D-41). 그 밖의 입력은 다시 묻는다. 입력이 끝나면 남은 질문은 "모름"으로 기록하고 그렇게 알린다. `--no-input`이면 묻지 않고 모두 "모름"이다.
- 해석에는 `EXPCOPILOT_MODEL`(없으면 기본 모델)을 쓴다. API 키가 없거나 해석이 빠지면 해석 섹션 없이 리포트를 만들고 이유를 출력한다. 종료 코드는 0이다(§5.6).
- 저장 위치는 `--out`(없으면 spec이 있는 폴더)이며, 다시 분석하면 덮어쓴다(§3.5). 리포트의 실행 명령은 받은 인자로 다시 만든다.
- 종료 코드: spec·CSV를 읽을 수 없거나 `draft`면 1, 그 밖에는 판단과 상관없이 리포트를 만들었으면 0이다(§4.4).

**`fetch`** (v0.4, D-61)

```text
expcopilot fetch --spec SPEC [--sql FILE]
```

- `--sql`이 없으면 확정된 spec은 `queries/results.sql`, 초안은 `queries/baseline.sql`(spec 폴더 기준)을 실행한다. 사본은 `<spec 폴더>/data/<SQL 이름>-<SHA-256 앞 8자>.csv`, 기록은 같은 이름의 `.fetch.json`(`QueryRecord`)이다.
- 출력: 저장한 행 수, 연결 정보(비밀번호를 가리고 SQLAlchemy의 퍼센트 인코딩을 푼 것), 사본 경로, (확정이고 지금이 확정 시각 + 권장 기간 전이면) peeking 경고와 그 사본의 분석이 V03으로 보류된다는 안내(D-62), 다음 명령(확정이면 `analyze <사본> --spec`, 초안이면 `baseline <사본> --spec`).
- 종료 코드 1: spec을 읽을 수 없음, `EXPCOPILOT_DB_URL` 없음, SQLAlchemy 없음, SQL 파일을 읽을 수 없거나 비었음(UTF-8로 읽는다), 연결 실패, 쿼리 오류, 행을 돌려주지 않는 쿼리. 이때 사본과 임시 파일은 남지 않는다. 오류 문장의 비밀번호는 `***`로 바꾸고, SQLAlchemy가 읽지 못하는 URL은 오류 종류만 보여 준다(구문 오류 문장이 비밀번호 일부를 담을 수 있다).

### 4.3 환경 변수

| 변수 | 용도 | 필요 시점 |
|---|---|---|
| `OPENAI_API_KEY` | OpenAI 인증 (SDK가 직접 읽음) | `design`, LLM 해석 |
| `OPENAI_BASE_URL` | OpenAI 호환 엔드포인트 (SDK가 직접 읽음, best-effort) | 선택 |
| `EXPCOPILOT_MODEL` | 사용할 모델 이름 | 선택. 기본 `gpt-6-luna`(D-34). Chat Completions에서 tool calling을 지원하는 모델이어야 한다 |
| `EXPCOPILOT_DB_URL` | `expcopilot fetch`와 화면의 "DB에서 가져오기"가 접속할 SQLAlchemy 연결 URL(예: `postgresql+psycopg://user:pass@host/db`). 저장하거나 출력하지 않고, 메시지에는 비밀번호를 가린다 | 선택 (D-61) |
| `EXPCOPILOT_LANG` | 실험이 없는 출력(도움말, `sample-size`, spec을 읽기 전 오류)의 언어. `ko`로 시작하면 한국어, 그 밖에는 영어 | 선택. 기본 `en`(`DEFAULT_LANGUAGE`, D-41). 실험이 있는 출력은 요청 언어를 따르고 이 값을 보지 않는다. 도움말은 프로그램이 시작할 때 읽는다 |

- 요청에는 항상 `reasoning_effort: "none"`(D-34)과 `max_completion_tokens`(D-36)를 보낸다. OpenAI 호환 서버는 이 값들을 받아들여야 한다(best-effort, D-01).
- `agent/client.py`는 키가 없으면 요청 전에 `MissingApiKeyError`를 낸다. `design`은 이때 LLM 없이 쓸 수 있는 명령(`sample-size`, `validate`, `analyze --no-llm`)을 안내하고(W2-5, W3-8), `analyze`는 해석 없이 리포트를 만든다.

`.env` 파일 자동 로딩은 하지 않는다(의존성 추가 없음).

### 4.4 종료 코드

| 코드 | 의미 |
|---|---|
| 0 | 명령 수행 완료. 경고가 있거나, 타당성이 무효이거나, 의사결정 가이드가 `HOLD`여도 리포트를 만들었다면 0 |
| 1 | 입력·실행 오류로 산출물을 만들지 못함(파일을 읽거나 저장할 수 없음 포함), `validate`에서 ERROR 이슈 발견, `draft` spec으로 `analyze` 실행 |
| 2 | CLI 사용법 오류 (Typer 기본) |
| 130 | `analyze` 중 Ctrl+C. 아무것도 저장하지 않았다고 알린다(W4-2). `design`의 Ctrl+C는 draft가 이미 저장되어 있으므로 0이다 |

안정화 규칙 (W4-2):

- 파일을 읽거나 저장하지 못하면 트레이스백 대신 경로와 이유를 알리고 종료 코드 1로 끝낸다.
- 출력을 파일로 리디렉션하면 Windows는 로캘 인코딩(예: CP949)을 쓰고, 여기에 없는 문자("—" 등)는 오류를 낸다. CLI는 시작할 때 stdout·stderr를 표시할 수 없는 문자만 `?`로 바꾸도록 설정한다. 저장하는 파일은 언제나 UTF-8이다.

---

### 4.5 로컬 화면 (`expcopilot ui`, D-51)

```text
expcopilot ui [--out experiments] [--port UI_PORT] [--model M] [--no-browser]
```

- `127.0.0.1:<port>`에만 연다. 포트가 쓰이고 있으면 오류와 함께 종료 코드 1이다. 열리면 주소를 출력하고, `--no-browser`가 아니면 브라우저를 연다. Ctrl+C로 끈다(종료 코드 0).
- 화면 문구는 `EXPCOPILOT_LANG`을, 실험에 대한 글(대화, 설계서, 오류)은 CLI처럼 요청 언어를 따른다(D-41).
- API 키가 없어도 목록, 설계서 보기, 분석(해석 제외)은 된다. 대화를 시작하면 CLI와 같은 안내(`NO_API_KEY_HELP`)를 오류로 돌려준다.

API (JSON, 화면 전용. 다른 프로그램이 쓰는 공개 API가 아니다):

| 요청 | 동작 |
|---|---|
| `GET /` , `GET /static/<file>` | `web/`의 정적 파일 |
| `GET /api/strings` | 화면 문구(영어 문장 → 화면 언어 문장)와 화면 언어 |
| `GET /api/experiments` | `--out` 아래 각 폴더의 `spec.json`에서 id, 제목, 상태, 수정 시각. 읽을 수 없는 spec은 `error`와 함께 표시한다 |
| `GET /api/experiments/<id>` | 제목, 상태, 분석할 수 있는지(`analyzable`: 확정되고 계획이 있다), 과거 데이터로 기준값을 넣을 수 있는지(`baseline`: 초안이고 Primary가 분석 가능한 유형, D-57), DB에서 가져오기의 쿼리(`query`: 실험 폴더 기준 SQL 파일 위치 `path`, 내용 `sql`(없으면 빈 글), 비밀번호를 가린 연결 정보 `database`(URL이 없으면 빈 글), D-61), `design.md`·`conversation.md`·`report.md`의 HTML(`markdown_html`, 파일이 없으면 빈 글. 설계서는 없으면 spec에서 만든다) |
| `POST /api/experiments/<id>/data?name=…` | 본문은 파일 바이트 그대로(`application/octet-stream`, D-54)이고, 쿼리는 원래 파일 이름(`name`)과 `user_col`·`variant_col`·`encoding`(비면 CLI 기본값)이다. 서버가 조금씩 읽어 `data/`의 임시 파일에 쓰고, CSV로 읽히면 사본을 `data/`에 저장하고(D-52) 사본 이름, 형식(`user`·`aggregated`, D-53), 인코딩 경고, 품질 검사 결과(통과 여부, 실패 항목과 사유, Q01 실패로 건너뛴 항목, 교차 배정 ID 예시), 통과했으면 확인 질문(코드와 요청 언어 문장)을 돌려준다. 확정되지 않은 spec은 409, CSV로 읽을 수 없으면 422(임시 파일을 지우고 사본을 남기지 않는다), `Content-Length`가 없거나 본문이 그보다 짧으면 400 |
| `POST /api/experiments/<id>/fetch` | `{}`. 실험 폴더의 `queries/results.sql`(확정) 또는 `queries/baseline.sql`(초안)을 `EXPCOPILOT_DB_URL`의 DB에서 실행해 사본을 만들고, 확정이면 데이터 받기(`data`)와 같은 답(사본 이름, 형식, 검사 결과, 질문)에 peeking 경고를, 초안이면 기준값(`baseline`)과 같은 답을 돌려준다. 둘 다 가져온 행 수와 위치 문장(`fetched`)을 더한다. 열 이름은 기본값(`user_id`, `variant`)이라 쿼리가 맞춘다. SQL 파일·URL·SQLAlchemy가 없거나 SQL이 비었으면 400, 연결·쿼리 오류는 422(사본 없음), 가져온 사본이 CSV 검사에서 막히면 422(사본은 쿼리가 돌려준 그대로 남는다), 초안인데 그 실험의 대화가 진행 중이면 409 (D-61) |
| `POST /api/experiments/<id>/baseline?name=…` | 과거 데이터로 초안의 기준값(D-57). 본문은 파일 바이트 그대로(`application/octet-stream`), 쿼리는 `name`·`user_col`·`encoding`. 데이터 받기와 같이 조금씩 받아, `past_data.summarize`가 통과하면 사본을 `data/`에 두고 `past_data.record`로 spec과 `design.md`를 저장한다. 계산한 값(이름과 표시)과 문장(단위 수·파일, 바꾼 입력, D023)을 돌려준다. 확정된 spec·그 실험의 대화가 진행 중이면 409, 데이터 문제는 422(사본 없음) |
| `POST /api/experiments/<id>/analyze` | `{file, user_col?, variant_col?, encoding?, answers, interpret}`. `data/`의 사본을 다시 읽어 품질 검사부터 CLI 순서대로 분석하고 저장한다. `answers`는 U01~U04(집계형이면 U05까지)에 대한 `yes`·`no`·`unknown`이고 빠진 답은 "모름"이다(품질 검사가 실패하면 쓰지 않는다). 요약 문장(CLI가 끝에 출력하는 판단·타당성·근거·현재까지의 방향·저장 위치), 해석이 빠진 이유, `report.md` HTML을 돌려준다. 없는 사본은 404, 잘못된 답 코드·값은 400, 확정되지 않은 spec은 409 |
| `GET /api/conversations` | 아직 끝나지 않은 대화(id, spec id). 화면을 새로 고치면 마지막 대화에 다시 붙어 이벤트를 처음부터 받는다 |
| `POST /api/conversations` | `{request}`로 새 설계, `{spec_id, message?}`로 저장된 설계 이어 가기. 대화 id를 돌려준다 |
| `GET /api/conversations/<cid>/events?after=n` | n번째 뒤의 이벤트. 새 이벤트가 없으면 `UI_POLL_SECONDS`까지 기다린다. 지금 무엇을 기다리는지(`message`·`confirm`·없음)와 끝났는지 함께 |
| `POST /api/conversations/<cid>/messages` | `{text}` 사용자 메시지. 메시지를 기다리지 않을 때는 409 |
| `POST /api/conversations/<cid>/confirm` | `{confirmed, reason?}` 확인 답. 확인을 기다리지 않을 때는 409 |
| `POST /api/conversations/<cid>/stop` | 대화를 멈춘다(메시지 대기면 `quit`, 확인 대기면 `interrupted`, CLI의 `/quit`·Ctrl+C와 같다) |

- 이벤트: `user`, `copilot`(모델 글과, 모델이 쓴 Markdown을 `markdown_html`로 바꾼 HTML), `table`(코드 계산 표: 제목·열·행·메모, D-45), `confirm`(spec에서 코드가 만든 확인 문장(결정, 배정 단위, 측정 기간, 계획)과 경고, CLI 확인 화면과 같은 글, 설계서 HTML. 모델의 말은 넣지 않는다), `saved`(spec id), `ended`(종료 이유, 안내 문장, spec id). `conversation.md`에는 CLI와 같은 형식으로 적는다.
- 대화 하나는 스레드 하나에서 `design_agent.run`을 돌린다. `Session.ask`·`confirm`은 큐에서 답을 기다리고, `say`·`show`·`save`는 이벤트를 쌓고 `DesignFiles`로 저장·기록한다. LLM 오류는 `ended` 이벤트에 CLI와 같은 문장으로 담는다.
- 화면을 새로 고치거나 닫아 기다리던 요청이 끊기면 조용히 넘어간다(터미널에 traceback을 남기지 않는다).
- 분석 화면(D-52): 확정된 실험에 "결과 분석" 보기가 있다. CSV 고르기(사용자 단위나 집계형. 형식은 `--format auto`처럼 파일에서 판별한다. 열 이름과 인코딩은 접힌 고급 설정, 기본 `user_id`·`variant`·자동) → 데이터 검사 → 통과하면 확인 질문 네 개(집계형이면 다섯 개. 각각 예·아니요·모름을 모두 골라야 분석 버튼이 켜진다)와 "AI 해석 넣기"(기본 켬) → 분석 → 요약 카드와 리포트. 검사가 실패하면 실패 항목과 사유를 보여 주고 질문 없이 판단 보류 리포트를 만든다. `report.md`가 있으면 "리포트" 보기가 생긴다.
- 분석 요청 하나는 해석까지 끝나야 응답한다(로컬 단일 사용자라 대화처럼 스레드·이벤트로 나누지 않는다). 해석 모델은 `--model`, 없으면 `EXPCOPILOT_MODEL`이다. API 키가 없으면 해석 없이 저장하고 이유를 함께 돌려준다(CLI와 같다).
- 교차 배정 ID 예시는 CLI 터미널처럼 화면에만 보이고 저장하지 않는다.
- 사본 이름은 원래 파일 이름에서 글자·숫자·`.`·`-`·`_`만 남긴다(나머지는 `_`, 비면 `results`). 분석 요청의 `file`은 `data/` 바로 아래 이름만 받는다.
- 보안: `Host`가 `127.0.0.1:<port>`·`localhost:<port>`가 아니면 403, POST의 `Content-Type`이 `application/json`(데이터 받기는 `application/octet-stream`)이 아니면 415. 둘 다 CORS 단순 요청 형식이 아니어서 다른 사이트의 요청은 브라우저의 사전 요청에서 막힌다(서버는 CORS 헤더를 보내지 않는다). POST는 거절하더라도 본문을 먼저 다 읽고 응답한다(읽지 않은 데이터를 남기고 닫으면 응답 전에 연결이 끊길 수 있다). 데이터 받기는 본문을 `UPLOAD_CHUNK_BYTES`씩 읽어 임시 파일에 쓰거나, 거절할 때는 읽어 버린다. 다른 사이트가 브라우저를 통해 이 서버에 요청하는 것(CSRF, DNS rebinding)을 막는다. 화면 HTML에 넣는 글은 모두 이스케이프한다.

## 5. LLM Agent

### 5.1 설계 대화 루프 (`design_agent.py`)

```text
spec = 새 draft (기본값은 source=default) 또는 --spec으로 불러온 draft
messages = [system_prompt, spec_요약(context), 사용자_최초_요청]

for turn in 1..AGENT_MAX_TURNS:
    for step in 1..AGENT_MAX_TOOL_CALLS_PER_TURN:
        reply = client.complete(messages, tools=TOOLS)
        if reply에 tool_calls가 있으면:
            각 도구 실행 → 결과를 messages에 추가 → spec 변경 시 draft 저장
            finalize가 승인되면 저장하고 종료
            continue
        reply.text를 출력 (사용자에게 하는 질문 또는 설명)
        break
    user_input = 입력 받기   # /show, /quit 처리
    messages에 user_input 추가, 최신 spec 요약을 context로 갱신

한도 초과 → draft 저장, "--spec으로 이어서 진행하세요" 안내 후 종료
```

- **spec이 상태다.** LLM에 보내는 대화 기록은 메모리에만 둔다. 이어서 진행할 때는 spec 요약을 context로 넣어 시작한다. 사람이 읽도록 `conversation.md`에 대화를 남기지만(D-37) 다시 읽어 LLM에 보내지 않는다.
- 확정은 LLM이 아니라 CLI가 한다. `finalize_design`이 ERROR 없이 통과하면 CLI가 설계 요약(입력값 ← 인용, 출처 표시)을 보여 주고 `y/N`을 묻는다. 사용자가 거절하면 그 사유를 사용자 메시지로 대화에 추가한다.

구현 세부 (W2-5, `agent/design_agent.py`). 입력·출력·확인·저장은 `Session`으로 받아서 CLI와 테스트가 같은 루프를 쓴다.

- 한 턴은 모델이 도구를 여러 번 부른 뒤 사용자에게 말할 때까지다. 마지막 턴(`AGENT_MAX_TURNS`)이 끝나면 답할 수 없는 입력을 받지 않고 바로 끝낸다(`turn_limit`).
- 모델이 도구 호출과 함께 사용자에게 글을 쓰면 그 글을 보여 주고, 도구를 실행한 뒤 턴을 끝낸다. 도구 결과는 사용자의 답과 함께 다음 요청에 들어간다. `finalize_design`이 함께 있으면 글을 보여 준 뒤 확인 단계로 간다(W2-6). 실제 모델이 질문과 도구 호출을 한 응답에 섞어 보내는데, 그 글을 숨기고 계속 진행시키면 사용자 답 없이 답을 지어내 기록하려 했다.
- 턴당 도구 호출 한도는 한 응답 안의 호출도 하나씩 센다. 한도에 닿으면 그 응답의 호출까지 실행·저장하고 끝낸다(`tool_limit`).
- 연속 오류는 없는 도구·깨진 인자(`ToolOutcome.invalid_call`)만 센다. evidence나 범위로 거부된 항목은 사용자에게 다시 물어야 하는 정상 결과라서 세지 않는다. 3회 연속이면 사용자에게 다시 말해 달라고 알리고 입력을 받는다.
- 도구가 spec을 바꿀 때마다 `updated_at`을 갱신해 저장한다. 확정(`designed`)된 spec이 바뀌면 `draft`로 되돌리고 `confirmed_at`을 지운다.
- 첫 저장 뒤에는 slug를 바꿀 수 없다(§3.5). `--spec`으로 이어서 진행하면 처음부터 고정이다. 고정된 뒤 받은 slug는 거부하고 나머지 필드는 반영한다.
- 확인을 거절하면 "I am not confirming the design yet. <사유>"를 사용자 메시지로 넣는다. 사유도 사용자 발화이므로 evidence 인용 대상이다. 확정하면 `status=designed`, `confirmed_at`을 기록해 저장한다.
- 매 요청은 [시스템 프롬프트, 최신 설계 JSON(스키마 버전·시각 제외), 대화 기록] 순서다. 재개할 때는 최초 요청 대신 빠진 것을 묻게 하는 시스템 안내로 시작한다.
- `/show`는 LLM을 부르지 않고 요약(제목·id·상태, 빠진 입력, 계획, 이슈, 미결 질문)을 보여 준다. 빠진 입력 줄과 겹치는 D004는 이슈에서 뺀다(P4). 빈 입력은 무시한다. `/quit`과 입력 끝은 `quit`, Ctrl+C는 확인 프롬프트에서도 `interrupted`다.
- LLM 오류는 루프 밖으로 전달한다. 그 전의 변경은 이미 저장되어 있다.
- (D-45) 도구 결과에 보여 줄 표(`ToolOutcome.shown`)가 있으면 `Session.show`로 사용자에게 바로 보여 준다.
- (D-46) 모델의 글에 요청 언어 밖의 글자가 있으면 그 응답을 버리고(도구도 실행하지 않는다) 이유를 적은 시스템 메시지를 붙여 한 번 더 요청한다. 시스템 메시지는 그 재요청에만 쓰고 대화 기록에 남기지 않는다.
- (D-47) `pause_design`이 통과하면 그 응답의 도구까지 실행·저장한 뒤 `paused`로 끝낸다.

### 5.2 도구

도구는 7개로 제한한다(P4에서 `feasibility`, `pause_design`을 더했다). 상태를 바꾸는 도구는 실행 후 항상 `recompute → validate_design → draft 저장`을 거치고,
결과로 `{ok, rejected, missing_inputs, plan, issues}`를 돌려준다. 그래서 LLM이 계산 도구 호출을 잊을 수 없다.

| 도구 | 인자 | 동작 | 우선순위 |
|---|---|---|---|
| `update_experiment` | `title?`, `slug?`, `context?`, `hypothesis?`, `variants?`, `randomization_unit?`, `measurement_window?`, `assignment_source?`(D-55), `risks?`, `open_questions?`, `assumptions?` | 텍스트 필드 갱신 | Must |
| `set_metrics` | `metrics[]` (`name, role, type, definition, desired_direction, column?, data_source?, note?`, `data_source`는 D-55) | 지표 목록 교체 | Must |
| `record_inputs` | `items[]` (`field, value, evidence`) | 수치·범주 입력 기록. 항목별 evidence 검증(§5.3) | Must |
| `mde_tradeoff` | 없음 | 현재 baseline·트래픽으로 MDE 후보 표 계산(§6.4) | Should |
| `feasibility` | 없음 | 기준 비율(없으면 후보 여러 개) × 코드가 고른 기간별 최소 감지 효과 표(§6.4.1, D-44) | P4 |
| `pause_design` | `user_agreed` | 사용자가 동의하면 설계를 멈추고 대화를 끝냄. 인자는 마지막 사용자 메시지에서 인용한 동의의 말(D-47) | P4 |
| `finalize_design` | 없음 | 검증 후 ERROR가 없으면 CLI 확인 단계로 넘김 | Must |

`record_inputs`의 `field`는 `baseline_rate, mde, mde_type, alpha, power, treatment_share, daily_eligible_users, weekly_eligible_users, monthly_eligible_users, traffic_fraction` 중 하나다. 신규 대상 수 세 필드는 정수이고 하나만 남는다(D-43).
인자 스키마는 Pydantic 모델에서 생성하고, 받은 인자도 같은 모델로 검증한다.

구현 세부 (W2-4, `agent/tools.py`. 인자 모델과 `ToolOutcome`은 `agent/tool_types.py`, `mde_tradeoff`·`feasibility`는 `agent/compute_tools.py`):

- 도구는 순수 함수다. `execute(spec, name, arguments, user_messages, *, slug_locked=False)`가 재계산된 새 spec과 LLM에 돌려줄 결과, 확인 단계로 넘길지(`finalize`), 잘못된 호출인지(`invalid_call`)를 `ToolOutcome`으로 반환하고, draft 저장은 대화 루프(`design_agent.py`)가 한다. `slug_locked`이면 slug만 거부한다(W2-5).
- 상태를 바꾸는 도구의 결과: `{ok, applied, rejected, missing_inputs, plan, issues}`. `rejected`에는 항목별 거부 사유가 들어가고, 통과한 항목은 그대로 반영된다.
- `update_experiment`: 넘긴 필드만 바꾼다. `hypothesis`는 넘긴 항목만 합치고, `slug`는 `^[a-z0-9-]{3,40}$`를 통과하면 `id`를 `<created_at 날짜>-<slug>`로 바꾼다. 형식이 틀린 slug는 거부하고 나머지는 반영한다. `assignment_source`는 사용자 메시지에 있는 문구일 때만 반영한다(D-59).
- `set_metrics`(D-59): 지표 이름은 영문 snake_case, 데이터 출처는 사용자 메시지의 문구, `column`·`denominator_column`은 사용자 메시지의 문구이거나 공백·기호 없는 이름이어야 한다. 하나라도 어기면 목록 전체를 거부하고(정의의 숫자 검사와 같다) 지표마다 이유를 돌려준다.
- `mde_tradeoff`: spec을 바꾸지 않고 `{ok, direction, rows, note}`를 돌려준다. 방향은 Primary 지표를 따른다. baseline이나 Primary가 없으면 무엇이 필요한지 알려 준다.
- `finalize_design`: ERROR가 있으면 `ok: false`와 이슈를, 없으면 `ok: true`와 CLI 확인 단계로 넘긴다는 표시를 돌려준다.
- `feasibility`: spec을 바꾸지 않고 `{ok, direction, baseline_known, periods, rows, note}`를 돌려준다. `periods`는 기간마다 일수·이름·그룹별 수·합계, `rows`는 기준 비율마다 기간별 최소 감지 비율과 정규 근사 주의 표시다. Primary 지표와 신규 대상 수가 없으면 무엇이 필요한지 알려 준다. 같은 내용을 표로 사용자에게 보여 준다(D-45).
- `pause_design`: `user_agreed`가 마지막 사용자 메시지에 들어 있으면(evidence와 같은 정규화) spec을 바꾸지 않고 대화를 끝낸다는 표시(`pause`)를 돌려준다. 없으면 먼저 멈출지 물으라는 오류를 돌려준다(D-47).
- `record_inputs`의 항목에 `assumed: true`를 주면 출처가 `assumed`가 된다. `baseline_rate`에만 허용한다(D-49).
- 보여 줄 표(D-45): `mde_tradeoff`·`feasibility`는 항상, 상태를 바꾸는 도구는 계획의 숫자(표본, 필요·권장 기간)가 새로 생기거나 바뀐 때 `ToolOutcome.shown`에 제목·열·행(요청 언어 문자열)을 담는다.
- 없는 도구, 깨진 JSON, 스키마에 맞지 않는 인자는 spec을 바꾸지 않고 `{ok: false, error}`로 무엇이 틀렸는지 알려 준다. 계산 도구에 인자를 넘겨도 거부된다.

### 5.3 evidence 검증

LLM이 사용자가 말하지 않은 숫자를 기록하지 못하게 하는 핵심 장치다.

1. `evidence`는 이번 세션의 사용자 메시지 중 하나에 부분 문자열로 들어 있어야 한다(공백 정규화, 대소문자 무시 후 비교).
2. 수치 필드는 evidence에서 숫자를 추출해(쉼표 제거, `천`·`만`·`k` 배수 해석) 값이 그중 하나와 같아야 한다. 비율 필드(`baseline_rate`, `mde`, `alpha`, `power`, `treatment_share`, `traffic_fraction`)는 숫자 뒤에 `%`나 `%p`가 붙어 있으면 그 수의 1/100과 같아도 된다.
   - 예: `"전환율은 10% 정도고"` → `baseline_rate=0.10` 통과, `0.01` 거부
   - 예: `"하루 방문자는 2,000명쯤"` → `daily_eligible_users=2000` 통과
   - 예: `"2만 명"` → `20000` 통과
3. 범주 필드(`mde_type`)는 규칙 1만 적용한다.
4. 값 범위는 §7 D005와 같은 범위로 검사한다.
5. 실패하면 거부 사유를 도구 결과로 돌려준다. LLM은 사용자에게 숫자로 다시 확인해야 한다.
6. 기본값(`source=default`)은 시스템이 evidence 없이 설정한다. 기본값을 바꾸려면 사용자 발화 인용이 필요하다.

구현 세부 (W2-4, `agent/evidence.evidence_problem`). 위 규칙의 취지 안에서 다음을 정했다.

- 정규화: 전각 문자를 반각으로 바꾸고(예: `１０％` → `10%`), 대소문자를 무시하고, 공백을 하나로 줄인다.
- **숫자를 자르는 인용은 거부한다.** 예: "하루 2,000명"에서 `2`나 `2,`만 인용해 2명으로 기록하는 경우. 인용의 시작이나 끝이 숫자 중간이면 인용으로 인정하지 않는다.
- 퍼센트 표시로 `%`·`%p` 외에 "퍼센트"·"프로"도 인정한다(한국어 사용자가 흔히 쓰는 표현).
- 배수 단위: "천"·"만"이 붙은 숫자는 곱한 값만 인정하고(예: "2만"은 20000이며 2는 아니다), "k"는 숫자에 붙어 있을 때만 배수로 본다(예: "3k").
- 한글로 쓴 수("이천 명")는 숫자로 읽지 않는다. 이때는 숫자로 다시 물어야 한다.
- 검사 순서: 값의 형식(숫자·정수·`relative`/`absolute`) → 인용이 사용자 발화에 있는지 → 인용이 그 숫자를 말하는지 → 허용 범위(`validation.out_of_range`, §7 D005와 같은 정의).

**의도한 트레이드오프:** 사용자가 Agent의 제안에 "응"처럼 숫자 없이 동의하면 값이 기록되지 않는다. 명시성을 편의성보다 우선한다. 프롬프트는 사용자가 숫자로 답하도록 질문하게 한다.

**한계:** 의미를 잘못 이해하는 경우(예: 전체 방문자를 신규 방문자로 착각)는 막지 못한다. 그래서 확정 전 요약에 `값 ← "인용"` 형태로 근거를 보여 주고 사용자가 검토한다.

**자유 텍스트의 숫자 (P1, 2026-11-07):** 상황·결정, 가설, 측정 기간, 위험, 지표 정의·메모에 든 숫자는 사용자 메시지 어딘가에 같은 숫자로 나와야 한다(`evidence.unsaid_numbers`, 전각 숫자와 천 단위 쉼표는 같게 보고, `error_v2`처럼 식별자 안의 숫자는 세지 않는다). 아니면 그 항목만 거부하고 사용자에게 물으라고 돌려준다. 실제 모델이 사용자가 말하지 않은 측정 기간("첫 방문 후 7일")을 써 넣은 것을 보고 더했다. 글자로 쓴 수는 잡지 못한다.

**적용 범위:** evidence 검증은 Agent 경로에만 적용한다. CLI 옵션이나 사람이 직접 작성한 spec의 값은 작성자가 책임진다(`source=user`, evidence는 `"CLI --baseline"` 등 또는 생략).

### 5.4 설계 프롬프트 원칙

- v0.1 지원 범위(두 그룹, 사용자 단위, 이항 Primary, 양측, 고정 표본)를 명시한다.
- 숫자는 추정하거나 가정하지 않는다. "업계 평균" 같은 수치를 제시하지 않는다. 필요한 값은 묻고 `record_inputs`로 기록한다.
- 한 번에 질문은 2개까지 한다.
- MDE는 상대인지 절대인지 반드시 확인한다. 사용자가 MDE를 모르면 `mde_tradeoff`를 호출한다.
- 트래픽은 "하루에 새로 들어오는 고유 대상 사용자 수"(D-12)인지 확인한다. 사용자가 "방문자", "PV"처럼 다른 기준으로 말하면 그대로 기록하지 않고 다시 묻는다.
- 지표 정의는 "누구 중 몇 %가 무엇을 했는가"(분모 = 실험 대상 사용자) 형태로 쓴다. 이 형태가 아니면 `unsupported`로 분류하고 이유를 `note`에 쓴다.
- 지원 범위 밖 요청(세 그룹 이상, 매출 평균을 Primary로 등)은 이유를 설명하고 대안(이진 대체 지표 등)을 제안한다.
- 매 턴마다 시스템이 최신 spec 요약을 context로 넣는다.
- (D-39) 단계별 인터뷰로 진행한다. ① 상황과 결정(무슨 일이 있고, 결과로 무엇을 정할지) ② 개입과 비교군(정확히 무엇을 하고, 대조군은 무엇을 받는지. 아무것도 하지 않는 대조군이 부담되면 늦게 받는 대안) ③ 대상·시점·배정 단위(누가 언제 실험에 들어오는지, 사용자인지 고객사인지, 누가 어떻게 무작위로 나누는지) ④ 측정(단위당 0/1인 Primary와 정의, 측정 기간, Guardrail, 데이터를 뽑을 수 있는지) ⑤ 실현 가능성(기준 전환율, 하루 신규 대상 단위 수, MDE, 기간. 너무 길면 대안을 함께 따진다) ⑥ 위험(오염, 윤리·운영 부담과 대응. 모델이 보이는 위험을 제안하고 사용자와 대응을 정한다) ⑦ 설계 요약과 함께 확정 단계를 부른다. 터미널 확인 화면에는 결정·배정 단위·측정 기간·위험을 코드가 그대로 보여 준다.
- 기간은 계획 표본을 모으는 데 걸리는 일수다. 측정 기간이 있으면 마지막 단위가 들어온 뒤 그만큼 지나야 결과가 모두 나온다고 함께 말하되, 두 숫자를 더하지 않는다(더하면 모델이 만든 숫자가 된다).
- 사용자가 이미 말한 것은 다시 묻지 않는다. 각 단계에서 왜 묻는지 짧게 설명하고, 선택지와 장단점과 추천을 준다. 숫자는 여전히 사용자에게서만 받는다.

W2-6 실제 모델 시험에서 더한 원칙(`agent/prompts.py`, 도구 설명):

- 사용자의 언어로만 답한다. 제목·가설·지표 정의도 그 언어로 쓰고 slug만 영어다. 다른 언어가 섞이는 일이 있었다.
- Guardrail은 Primary가 보여 주지 않는 피해(오류, 문의, 환불 등)다. Primary의 반대(예: 가입 미완료)는 Guardrail이 아니다.
- 사용자에게 글을 쓰면 턴이 끝난다. 필요한 도구를 먼저 부르고, 질문할 때는 질문 내용을 빠짐없이 쓴다("두 가지를 알려주세요"만 쓰지 않는다).
- 숫자는 사용자가 이 대화에서 말한 뒤에만 기록한다. 질문하는 응답에서 그 답을 기록하지 않는다.
- `mde_tradeoff`는 기준 전환율이 기록되고 사용자가 MDE를 모를 때만 부른다.
- 사용자가 앞서 말한 숫자의 의미를 확인해 주면, 다시 말하게 하지 않고 앞 메시지를 인용해 기록한다.

P4에서 더한 원칙(2026-11-09):

- 신규 대상 수는 "하루(또는 한 주, 한 달)에 새로 실험 대상이 되는 단위 수"라고 풀어서 묻고, 사용자가 말한 기간 단위 그대로 기록한다(D-43). 직접 나누지 않는다.
- 기준 비율을 모르면, 신규 대상 수를 먼저 받아 `feasibility`를 부르고 이 유입량으로 어느 정도 효과까지 확인할 수 있는지 설명한다. 기간이 길면 대안(대상 넓히기, 더 큰 효과만 보기, 기간 감수, 실험 없이 결정)과 장단점을 말한다(D-44).
- 도구가 보여 준 표와 계획은 사용자도 이미 봤다. 그 숫자를 다시 쓰거나 더하지 말고, 행·열을 가리키며 무엇을 뜻하는지 설명한다(D-45).
- 기준 비율을 알아 올 수 없으면 가정한 기준 비율로 설계할 수 있다고 설명한다. 사용자가 표의 행이나 자기 짐작에서 값을 골라 말하면 `assumed: true`로 기록하고, 계획이 그 가정에 기대며 대조군 결과가 실제 비율을 알려 준다고 말한다. 값을 대신 고르지 않는다(D-49).
- 사용자가 먼저 알아 와야 할 것이 있어 설계를 끝낼 수 없고 가정으로 진행하지도 않으면, 무엇이 빠졌고 어떻게 알 수 있는지 말하고 여기서 멈출지 묻는다. 동의하면 그 말을 인용해 `pause_design`을 부른다(D-47).

결과 데이터 준비에서 더한 원칙(2026-11-11, D-55. 2026-11-12부터 출처 인용과 이름 형식은 도구가 확인한다, D-59):

- ③에서 어느 단위가 어느 그룹에 배정됐는지 어디에 기록되는지 묻고 `assignment_source`에, ④에서 지표마다 그 0/1 값이 어디에 기록되는지(테이블, 이벤트 로그, CRM 보고서 등) 묻고 `data_source`에 사용자의 말로 남긴다. 아직 기록되지 않는다면 실험 전에 기록을 준비해야 한다고 말한다. 사용자가 모르면 미결 질문에 적는다(D020·D021 경고로 남는다).
- 두 필드는 사용자가 말한 것만 담는다. 말하기 전에는 비워 두고, "미정"·"확인 필요" 같은 자리표시자나 추측을 쓰지 않는다(2026-11-11 실제 모델 시험에서 자리표시자를 넣어 경고를 막을 뻔했다).

### 5.5 실패 처리

| 상황 | 처리 |
|---|---|
| 도구 인자 검증 실패 | 오류 메시지를 도구 결과로 돌려줘 LLM이 고치게 한다. 연속 `AGENT_MAX_CONSECUTIVE_TOOL_ERRORS`(3)회 실패하면 사용자에게 알리고 다음 입력을 받는다 |
| 턴·도구 호출 한도 초과 | draft 저장 후 종료, 이어서 진행하는 방법 안내 |
| API 오류·네트워크 오류 | 요청 1번은 `LLM_TIMEOUT_SECONDS`까지 기다린다(D-36). SDK 기본 재시도 후에도 실패하면 draft 저장, 오류 메시지 출력, 종료 코드 1. `agent/client.py`가 오류를 할 일을 알려 주는 메시지로 바꾼다: 키 거부 → `OPENAI_API_KEY` 확인, 한도 초과 → 대기·요금제 확인, 시간 초과 → 잠시 뒤 다시 시도, 연결 실패 → 네트워크·`OPENAI_BASE_URL` 확인, 모델 없음 → `EXPCOPILOT_MODEL` 확인, 요청 거부 → tool calling을 지원하는 모델 사용 |
| API 키 없음 | 시작 전에 확인하고, LLM 없이 쓸 수 있는 명령(`sample-size`, `validate`, `analyze --no-llm`)을 안내. `analyze`는 명령이 생기는 W3에서 안내에 넣는다 |
| Ctrl+C | draft 저장 후 종료 |
| 모델 글에 요청 언어 밖의 글자 | 보여 주지 않고 한 번 다시 요청, 그래도 남으면 그대로 보여 준다(D-46) |

### 5.6 결과 해석 (`interpret.py`)

- **입력:** `AnalysisResult`의 세 층 결과(집계 수치 포함), spec의 가설·지표 텍스트. 원시 데이터와 `user_id`는 넣지 않는다.
- **출력:** 강제 함수 호출(`tool_choice`)로 구조화한다. 필드는 `decision_echo, validity_echo, summary, interpretation, limitations[], next_actions[]`이며 Pydantic으로 검증한다.
- **판단 일치 검사:** `decision_echo`·`validity_echo`가 실제 코드와 다르면 출력을 버린다.
- **숫자 금지 검사 (D-26):** 해석 텍스트에는 숫자(0–9)가 없어야 한다. 지표 이름과 variant key 안의 숫자만 예외다. 수치는 바로 위 결정론적 섹션에 이미 있으므로 해석은 의미·한계·다음 행동만 말한다. 한계: "세 배"처럼 글자로 쓴 수는 잡지 못한다.
- **재시도:** 검사에 실패하면 `LLM_OUTPUT_MAX_RETRIES`(1)회 다시 요청하고, 그래도 실패하면 해석 섹션을 생략한다.
- **프롬프트 원칙:** 판단 코드를 바꾸거나 강화하지 않는다. `HOLD`이면 결론을 말하지 않는다. 유의하지 않은 결과를 "효과 없음"이나 "안전함"으로 말하지 않는다. `LAUNCH_CANDIDATE`여도 출시를 단정하지 않는다.
- **실패 시:** 해석 섹션 없이 리포트를 만들고 경고를 출력한다. 분석 자체는 실패로 처리하지 않는다.
- 리포트에서 해석 섹션은 "AI 해석 (검토 필요)"로 표시하고, 판단·수치 섹션과 분리한다.

구현 세부 (W3-7, `agent/interpret.py`):

- `interpret(client, result, spec) -> (Interpretation | None, 경고 | None)`. 도구 `write_interpretation` 하나를 `tool_choice`로 강제한다.
- payload: (D-42의 `Decision.provisional`은 넣지 않는다) 원래 요청, 가설, 변형, 지표(CSV 컬럼 제외), 계획 표본, SRM, 지표별 결과(집계 수·신뢰구간·outcome), 타당성 항목, 판단(표시 문구 포함). 입력 파일 경로·SHA-256·행 수, 원시 행, `user_id`는 넣지 않는다. 품질 검사 메시지에도 ID는 없다(§8.3).
- `decision_echo`·`validity_echo`가 다르면 다시 묻지 않고 버린다(§9.5). 판단을 다르게 읽은 모델에게 값을 베끼게 하지 않기 위해서다.
- 숫자 검사는 요약·해석·한계·다음 행동 전체에서 유니코드 숫자(전각 숫자 포함)를 찾는다. 지표 이름과 variant key 안의 숫자는 지운 뒤 검사한다.
- 숫자, 형식 오류, 도구 호출 없음은 `LLM_OUTPUT_MAX_RETRIES`(1)회 다시 요청한다. 다시 요청할 때는 거부 사유를 도구 결과로 돌려준다. API 오류는 다시 요청하지 않고 경고와 함께 해석을 뺀다.
- 해석의 언어는 원래 요청의 언어를 따른다(O-2). `Interpretation.model`에 쓴 모델 이름을 남긴다.

---

## 6. 통계 엔진 명세

모든 함수는 `stats.py`의 순수 함수다. 입력은 기본 타입, 출력은 `models.py`의 결과 모델이다.

### 6.1 표기

| 기호 | 뜻 |
|---|---|
| p_c | 대조군 전환율 (설계: baseline, 분석: 관측값) |
| p_t | 처리군 전환율 (설계: 목표값, 분석: 관측값) |
| Δ | p_t − p_c |
| r | 처리군 배정 비율 `treatment_share` |
| k | r / (1 − r). n_t = k · n_c |
| z_q | 표준정규분포의 q 분위수 |

### 6.2 표본 크기

```text
목표 전환율 (Primary 지표의 desired_direction을 따른다, D-32):
              increase:  p_t = p_c × (1 + mde) (relative),  p_t = p_c + mde (absolute)
              decrease:  p_t = p_c × (1 − mde) (relative),  p_t = p_c − mde (absolute)
              0 < p_t < 1 이어야 한다 (아니면 D005 오류)

n_c* = (z_{1−α/2} + z_{1−β})² · [ p_c(1−p_c) + p_t(1−p_t)/k ] / Δ²
n_c  = ⌈ n_c* ⌉,   n_t = ⌈ k · n_c* ⌉,   n_total = n_c + n_t
```

- 가정: 독립 관측, 정규 근사, 양측 검정, 사용자 단위 이항 지표, 고정 표본, 비합동 분산(§6.5 검정과 같은 가정).
- 기준값: p_c=0.10, 상대 MDE 10%, α=0.05, 검정력 0.80, 50:50 → **n_c = n_t = 14,749** (합동 분산 공식은 14,751).
- 기준값(감소 방향): p_c=0.10, 상대 MDE 10% 감소 → p_t=0.09, **n_c = n_t = 13,493**.
- 시그니처: `sample_size(p_control, mde, mde_type, direction, alpha, power, treatment_share) -> SampleSize`, `target_rate(p_control, mde, mde_type, direction) -> float`. 수학적으로 불가능한 입력(확률이 (0,1) 밖, mde ≤ 0 등)은 `ValueError`를 낸다. 정책 범위(`ALPHA_RANGE` 등)는 §7이 검사한다.

#### 6.2.1 연속형·비율 Primary의 표본 크기 (D-56)

```text
μ = 기준값 (연속형: 단위당 평균, 비율: Σ분자/Σ분모),  σ = 단위별 표준편차 (비율: 선형화 값의 표준편차, §6.5.2)
Δ = μ × mde (relative),  Δ = mde (absolute),  μ > 0 이어야 한다 (평균이 0 이하인 지표는 계산하지 않는다)
μ_t = μ + Δ (increase),  μ_t = μ − Δ (decrease)
n_c* = (z_{1−α/2} + z_{1−β})² · σ² · (1 + 1/k) / Δ²
n_c  = ⌈ n_c* ⌉,   n_t = ⌈ k · n_c* ⌉
```

- 가정: 두 그룹의 표준편차가 같다(처리가 평균만 옮긴다), 독립 관측, 정규 근사, 양측, 고정 표본. 분석은 Welch t-검정(연속형)·z-검정(비율)이라 정규 근사 공식보다 표본이 아주 조금 더 필요할 수 있다(그룹당 30 이상에서 무시할 만하다).
- 기준값: μ=50, σ=100, 상대 MDE 10%, α=0.05, 검정력 0.80, 50:50 → Δ=5, **n_c = n_t = 6,280** (`statsmodels.NormalIndPower`와 같은 값).
- 시그니처 (`stats_means.py`): `mean_sample_size(mean, sd, mde, mde_type, direction, alpha, power, treatment_share) -> SampleSize`. `SampleSize`의 `p_control`·`p_treatment`는 지표 유형과 상관없이 기준값과 목표값이다(이름은 이항에서 왔다).
- 왜도(과거 데이터)가 있으면 계획 표본이 근사 조건(§6.5.3)보다 작은지 검증(D023)이 본다.

### 6.3 기간

```text
daily_eligible      = daily_eligible_users
                      또는 weekly_eligible_users ÷ DAYS_PER_WEEK
                      또는 monthly_eligible_users ÷ DAYS_PER_MONTH      (D-43)
daily_in_experiment = daily_eligible × traffic_fraction
required_days       = ⌈ n_total / daily_in_experiment ⌉
recommended_days    = max(MIN_DURATION_DAYS,
                          ⌈ required_days / DURATION_ROUNDING_DAYS ⌉ × DURATION_ROUNDING_DAYS)
```

- `recommended_days > MAX_RECOMMENDED_DAYS`(56)이면 경고(D009)한다.
- 부동소수점 오차로 정확히 떨어지는 일수가 하루 늘지 않도록, `n_total / daily_in_experiment`를 소수 9자리에서 반올림한 뒤 올림한다(예: `290 / (100 × 0.29)`는 `10.000000000000002`로 계산된다).
- 시그니처: `duration(n_total, daily_eligible_users, traffic_fraction) -> Duration`. 하루 평균은 0보다 큰 실수다(D-43에서 정수 1 이상에서 바꿨다. 월 13곳이면 하루 0.43곳).
- 가정(결과에 표시): `daily_eligible_users`는 하루에 새로 들어오는 고유 대상 사용자 수다. 재방문자가 많으면 실제 기간이 더 길어진다.
- 종료 기준 문구: "두 그룹 모두 계획 표본(n_c, n_t)에 도달하고 권장 기간(recommended_days일)이 지난 뒤 한 번 분석한다. 중간 결과로 결론 내리지 않는다." 측정 기간(`measurement_window`)이 있으면 "마지막으로 들어온 단위의 측정 기간이 지날 때까지 기다린다"를 덧붙이고, 수는 배정 단위로 센다(D-38, D-40).

### 6.4 MDE 트레이드오프 표

- 후보: 상대 MDE ∈ `MDE_GRID_RELATIVE` = (0.02, 0.05, 0.10, 0.15, 0.20, 0.30). 목표 전환율이 (0, 1) 밖인 행은 뺀다(방향은 D-32를 따른다).
- 시그니처: `mde_tradeoff(p_control, direction, alpha, power, treatment_share, daily_eligible_users=None, traffic_fraction=1.0) -> list[MdeOption]`. 행마다 `sample_size`·`duration` 결과와 `exceeds_max_days`(권장 기간 > `MAX_RECOMMENDED_DAYS`)를 담는다. 하루 대상 사용자 수가 없으면 기간은 비운다. 입력이 잘못되면 행을 모두 빼는 대신 `ValueError`를 낸다.
- 열: 상대 MDE, 절대 MDE, p_t, n_c, n_t, required_days, recommended_days, 경고.
- 후보 숫자는 config에 고정된 격자다. LLM이 고르지 않는다.

#### 6.4.1 최소 감지 효과와 실현 가능성 표 (D-44)

§6.2 공식을 n_c에 대해 고정하고 p_t에 대해 풀면 이차방정식이 된다.

```text
n = min(n_c, n_t / k),  z = z_{1-α/2} + z_{1-β},  k = r / (1 - r)
(n + z²/k)·p_t² - (2n·p_c + z²/k)·p_t + (n·p_c² - z²·p_c(1-p_c)) = 0
증가: 큰 근,  감소: 작은 근   (p_c는 항상 두 근 사이에 있다)
```

- 근이 (0, 1) 밖이면 그 표본으로는 어떤 효과도 감지할 수 없다(`None`). 증가는 `n > z²·p_c/(1-p_c)`, 감소는 `n > z²·(1-p_c)/p_c`일 때만 근이 (0, 1) 안에 있다.
- 시그니처: `min_detectable_rate(p_control, n_control, n_treatment, direction, alpha, power, treatment_share) -> float | None`. 그 근을 목표 전환율로 `sample_size`를 다시 계산하면 그룹 크기가 주어진 수를 넘지 않는다(부동소수점 오차 1 이내).
- 실현 가능성 표: `feasibility(p_controls, daily_eligible, traffic_fraction, direction, alpha, power, treatment_share) -> Feasibility`. 기간 h일에 모이는 수는 `n_total = ⌊daily_eligible × traffic_fraction × h⌋`, `n_t = ⌊n_total × r⌋`, `n_c = n_total - n_t`다. 기간 선택은 D-44 규칙을 따르고, 칸마다 목표 전환율(없으면 `None`)과 정규 근사 주의 표시(어느 그룹이든 `n·p` 또는 `n·(1-p)`가 `MIN_CELL_COUNT` 미만)를 담는다.
- 기준 비율 후보는 `BASELINE_GRID`, 기간 후보는 `HORIZON_GRID_DAYS`로 config에 고정한다.

#### 6.4.2 연속형·비율 지표의 MDE 표와 실현 가능성 (D-56)

- MDE 표: 상대 MDE 후보(`MDE_GRID_RELATIVE`)를 μ에 곱해 §6.2.1로 계산한다. μ·σ가 있어야 한다.
- 최소 감지 효과는 닫힌 식이다: `n = min(n_c, n_t / k)`, `Δ_min = (z_{1−α/2} + z_{1−β}) · σ · √((1 + 1/k) / n)`, 목표값 `μ ± Δ_min`. 단위가 없거나, 감소 목표가 0 이하로 내려가야 하면 `None`(감지할 수 없음)이다. MDE 표의 행은 같은 이유로 감소 100% 이상을 뺀다.
- 실현 가능성 표는 μ·σ가 기록돼 있을 때 한 행이다(이항의 `BASELINE_GRID` 같은 후보는 없다: 표준편차는 과거 데이터나 사용자에게서 받는다, D-57). 칸마다 최소 감지 목표값과, 왜도를 알면 근사 조건(§6.5.3) 미달 표시.
- 시그니처: `min_detectable_mean(mean, sd, n_control, n_treatment, direction, alpha, power, treatment_share) -> float`, `mean_feasibility(mean, sd, skewness, daily_eligible, traffic_fraction, direction, alpha, power, treatment_share) -> Feasibility`.

### 6.5 결과 검정

```text
p̂ = x / n (그룹별)
Δ̂  = p̂_t − p̂_c
SE = √( p̂_c(1−p̂_c)/n_c + p̂_t(1−p̂_t)/n_t )
z  = Δ̂ / SE,     p = 2 · (1 − Φ(|z|))
(1−α) 신뢰구간:  Δ̂ ± z_{1−α/2} · SE

상대 개선:  L̂ = p̂_t / p̂_c − 1
SE_log   = √( (1−p̂_t)/(n_t·p̂_t) + (1−p̂_c)/(n_c·p̂_c) )
신뢰구간:   exp( ln(p̂_t/p̂_c) ± z_{1−α/2} · SE_log ) − 1
```

- 신뢰수준은 1−α를 따른다(α=0.05 → 95%). 검정과 신뢰구간이 같은 SE를 쓰므로 "p < α ⇔ 신뢰구간이 0을 포함하지 않음"이 항상 성립한다.
- 한쪽 그룹의 전환 수가 0이면 상대 개선 신뢰구간은 계산하지 않는다(`None`).
- SE = 0(두 그룹 모두 0% 또는 100%)이면 검정할 수 없으므로 `z`, `p_value`는 `None`이고 outcome은 `not_testable`이다.
- **근사 조건:** 각 그룹의 전환 수와 비전환 수가 모두 `MIN_CELL_COUNT`(10) 이상이어야 한다. 미충족이면 outcome은 `not_testable`이고, 다른 검정으로 대체하지 않는다(D-27).
- **outcome:** §6.7.1 규칙으로 정한다. 방향은 `desired_direction` 기준이다. increase 지표에서 Δ̂ > 0, decrease 지표에서 Δ̂ < 0이면 improvement 쪽, 반대면 degradation 쪽이다.
- **최대 악화 폭 (Guardrail):** 신뢰구간에서 악화 방향 끝값이다. increase 지표는 하한이 0보다 작을 때 그 값, decrease 지표는 상한이 0보다 클 때 그 값이다. 신뢰구간이 악화 쪽에 걸치지 않으면 `None`이다. "이만큼 나빠졌을 가능성을 배제할 수 없다"는 뜻으로만 표시한다.
- 기준값(시나리오 B, Primary): A 1,480/14,800, B 1,640/14,760 → Δ̂ = +1.111%p, 95% CI (+0.411%p, +1.812%p), z = 3.109, p = 0.00188, 상대 개선 +11.1% (95% CI +4.0%, +18.7%).
- 기준값(시나리오 B, Guardrail `had_error`, decrease): A 148/14,800, B 151/14,760 → Δ̂ = +0.023%p, 95% CI (−0.205%p, +0.251%p), p = 0.843 → `not_significant`, 최대 악화 폭 +0.251%p.
- 기준값(중간 관측): A 900/9,000, B 1,000/9,000 → Δ̂ = +1.111%p, 95% CI (+0.214%p, +2.009%p), p = 0.0153.

구현 세부 (W3-1, `stats.py`):

- 시그니처: `group_stats(variant, users, conversions) -> GroupStats`, `meets_normal_approximation(*groups) -> bool`, `compare_proportions(metric, role, desired_direction, control, treatment, alpha) -> MetricResult`. 사용자 수가 1 미만이거나 전환 수가 0~사용자 수 밖이면, 또는 α가 (0, 1) 밖이면 `ValueError`다.
- `compare_proportions`가 §6.7.1 outcome과 최대 악화 폭까지 정한다. 최대 악화 폭은 Guardrail이고 검정할 수 있을 때만 계산한다(`not_testable`이면 `None`).
- `not_testable`이어도 Δ̂와 신뢰구간은 계산해 두고, `z`·`p_value`만 `None`이다. 리포트가 이 값을 어떻게 보일지는 W3-6에서 정한다.
- 상대 개선: 점추정 `rel_lift`(대조군 전환율이 0이면 `None`)와 W3-2의 신뢰구간 `rel_ci`(한쪽 전환 수가 0이면 `None`, 근사 조건 미충족이어도 계산). `(1−p)/(n·p)`는 `(1−p)/x`로 계산한다.
- 정규분포 분위수는 `statistics.NormalDist`, p-value는 `math.erfc(|z|/√2)`(= 2·(1−Φ(|z|)))로 계산한다. 꼬리에서도 정확하고, 시뮬레이션에서 수만 번 불러도 빠르다.

#### 6.5.1 연속형 지표의 검정 (Welch, D-56)

```text
그룹별: n, ȳ (평균), s² (표본분산, 자유도 n−1), G₁ (왜도, 편향 적률 추정 m₃/m₂^{3/2})
Δ̂  = ȳ_t − ȳ_c
SE = √( s_c²/n_c + s_t²/n_t )
ν  = (s_c²/n_c + s_t²/n_t)² / [ (s_c²/n_c)²/(n_c−1) + (s_t²/n_t)²/(n_t−1) ]     (Welch–Satterthwaite)
t  = Δ̂ / SE,   p = 2 · (1 − F_ν(|t|))
(1−α) 신뢰구간:  Δ̂ ± t_{1−α/2, ν} · SE

상대 개선:  L̂ = ȳ_t / ȳ_c − 1     (ȳ_c ≠ 0)
SE_log   = √( s_t²/(n_t·ȳ_t²) + s_c²/(n_c·ȳ_c²) )     (두 평균이 모두 0보다 클 때만)
신뢰구간:   exp( ln(ȳ_t/ȳ_c) ± z_{1−α/2} · SE_log ) − 1
```

- 검정과 신뢰구간이 같은 SE와 자유도를 쓰므로 "p < α ⇔ 신뢰구간이 0을 포함하지 않음"이 성립한다.
- `not_testable`: 어느 그룹이든 n < 2, SE = 0, 또는 근사 조건(§6.5.3) 미충족. 다른 검정으로 대체하지 않는다.
- outcome과 최대 악화 폭은 §6.5와 같다(값의 단위는 지표 단위).
- 교차 검증: `scipy.stats.ttest_ind(equal_var=False)`의 t, p, 신뢰구간과 일치. 시뮬레이션: 치우친 분포(로그정규)에서 근사 조건을 채운 표본의 1종 오류율과 신뢰구간 포함률.
- 시그니처 (`stats_means.py`): `mean_stats(variant, values) -> GroupStats`(배정 단위별 값에서), `mean_stats_from_totals(variant, n, mean, sd, skewness=None) -> GroupStats`(집계형, D-58), `compare_means(metric, role, desired_direction, control, treatment, alpha) -> MetricResult`.

#### 6.5.2 비율 지표의 검정 (delta method, D-56)

```text
그룹별: 단위 i의 분자 x_i, 분모 y_i,  R̂ = Σx / Σy = x̄ / ȳ  (Σy > 0)
선형화 값:  l_i = (x_i − R̂ · y_i) / ȳ,   s_l² = l_i의 표본분산 (자유도 n−1)
          = (s_x² − 2R̂·s_xy + R̂²·s_y²) / ȳ²
Var(R̂) ≈ s_l² / n
Δ̂ = R̂_t − R̂_c,   SE = √( s_{l,t}²/n_t + s_{l,c}²/n_c )
z = Δ̂ / SE,   p = 2 · (1 − Φ(|z|)),   신뢰구간: Δ̂ ± z_{1−α/2} · SE
상대 개선 신뢰구간: §6.5.1과 같은 로그 척도, s²/ȳ² 대신 s_l²/R̂²
```

- 배정 단위 = 분석 단위가 유지된다: 한 행이 배정 단위 하나이고 분자·분모는 그 단위 안의 합계다(예: 사용자별 클릭 수와 세션 수).
- `not_testable`: Σy = 0, n < 2, SE = 0, 또는 선형화 값의 왜도로 본 근사 조건(§6.5.3) 미충족.
- 비율 Primary의 표본 크기는 §6.2.1에 σ = s_l(과거 데이터, D-57)을 넣는다.
- 교차 검증: 같은 자료로 손계산한 기준값, 큰 표본에서 R̂의 분산이 몬테카를로 분산과 맞는지, 시뮬레이션 신뢰구간 포함률.
- 시그니처: `ratio_stats(variant, numerators, denominators) -> GroupStats`, `compare_ratios(...) -> MetricResult`.

#### 6.5.3 평균·비율 검정의 근사 조건 (D-56)

- 그룹마다 `n ≥ max(MIN_UNITS_FOR_MEAN, SKEW_SAMPLE_FACTOR × G₁²)`. G₁은 연속형은 값의 왜도, 비율은 선형화 값의 왜도다(Cochran 1977: 표본평균이 정규에 가까우려면 n > 25·G₁²).
- 집계형 연속형에서 왜도 열이 없으면 데이터로는 `MIN_UNITS_FOR_MEAN`만 확인하고, 치우침은 사용자 확인 항목 U06으로 묻는다(D-58).
- 리포트의 근사 조건 미충족 표시는 이항과 같이 "검정 불가"이고, 필요한 단위 수를 함께 적는다.

### 6.6 SRM 검사

- 관측값: 그룹별 사용자 수. 품질 검사(Q01~Q07)를 모두 통과한 데이터에서만 계산하므로 제외되는 사용자는 없다.
- 기대 비율: spec의 `treatment_share`.
- 방법: 카이제곱 적합도 검정(자유도 1), `scipy.stats.chisquare`.
- `p < SRM_P_THRESHOLD`(0.001)이면 SRM으로 판단한다. 확인 항목 V01이 실패하고 타당성은 무효가 된다(§6.7.2).
- 기준값: 14,800 vs 14,760, 50:50 → χ² = 0.0541, p = 0.816 (통과).
- 시그니처 (W3-1): `srm_check(observed: dict[str, int], expected_share: dict[str, float]) -> SRMResult`. 키는 두 variant 키다. 키가 다르거나 두 개가 아니거나, 사용자 수가 음수이거나 모두 0이거나, 비율이 (0, 1) 밖이거나 합이 1이 아니면 `ValueError`다.

### 6.7 판단 구조

분석 결과는 세 층으로 나눈다(D-22). 각 층은 앞 층의 결과로만 정해지고, 모두 코드가 결정한다. LLM은 어느 층도 바꿀 수 없다.

```text
① 통계 결과 (Statistical Result)    지표별: 효과 추정, 신뢰구간, p-value, outcome
② 실험 타당성 (Experiment Validity)  실험 전체: 충족(valid) / 미완료(incomplete) / 무효(invalid) + 확인 항목 목록
③ 의사결정 가이드 (Decision Guidance) LAUNCH_CANDIDATE / NO_CLEAR_BENEFIT / DO_NOT_LAUNCH / HOLD
```

기존 판정 코드 6개와 플래그 4개를 대체한다. 열거값은 outcome 4개, 타당성 3개, 의사결정 4개다.

#### 6.7.1 통계 결과

지표마다 §6.5 계산 결과로 `outcome`을 하나 정한다.

| outcome | 조건 |
|---|---|
| `not_testable` | 근사 조건 미충족 또는 SE = 0 |
| `improvement` | p < α이고 `desired_direction` 쪽으로 변화 |
| `degradation` | p < α이고 반대 방향으로 변화 |
| `not_significant` | 그 외 |

- 통계 결과는 "데이터에서 무엇이 관측됐는가"만 말한다. 실험을 믿을 수 있는지, 출시해도 되는지는 말하지 않는다.
- 리포트의 통계 결과 제목은 타당성에 따라 바뀐다.
  - 충족: "분석 결과"
  - 미완료: "중간 관측 결과 (참고용, 의사결정 근거 아님)"
  - 무효: "신뢰할 수 없는 결과 (참고용)"
  - 품질 검사 FAIL이면 통계 결과를 계산하지 않는다.
- Secondary는 "탐색적, 다중 비교 보정 없음"으로 표시하고 판단에 쓰지 않는다.
- `unsupported` 지표는 "v0.1 분석 미지원 — 수동 확인 필요"로 표시한다.

#### 6.7.2 실험 타당성

확인 항목을 **누가 확인했는지**에 따라 세 종류로 나눈다(D-23). 리포트도 이 구분대로 표시한다(§10.4).

**(a) 데이터로 확인하는 항목:** CSV와 spec만으로 코드가 검사한다.

| 코드 | 항목 | 실패 시 |
|---|---|---|
| Q01~Q07 | 데이터 품질 (§8.3) | 무효 |
| V01 | SRM 없음 (§6.6) | 무효 |
| V02 | 두 그룹 모두 계획 표본 이상 (실제 사용자 수 ≥ spec의 n_c, n_t) | 미완료 |
| V03 | (DB에서 가져온 결과만, D-62) 가져온 시각 ≥ 설계 확정 시각 + 권장 기간(spec의 recommended_days일, 없으면 최소 7일). 실험은 확정 뒤에 시작하므로 이보다 이르면 권장 기간을 채웠을 수 없다. 확정 시각이 없으면 `skipped` | 미완료 |

**(b) 사용자 확인 항목:** CSV로는 알 수 없어서 `analyze`가 사용자에게 묻는다. 답은 "예 / 아니요 / 모름"이고, 검증이 아니라 **사용자 진술**로 기록한다.

| 코드 | 질문 ("예" = 조건을 지킴) | 아니요 | 모름 |
|---|---|---|---|
| U01 | 실험을 권장 기간(spec의 recommended_days일, 없으면 최소 7일) 이상, 7일 단위로 운영했나요? | 무효 | 미완료 |
| U02 | 계획 표본에 도달하기 전에 결과를 보고 실험을 멈추거나 결론을 내리지 않았나요? (결과와 상관없는 사정으로 멈췄다면 "예", D-42) | 무효 | 미완료 |
| U03 | 실험 중에 변형, 배정 비율, 실험 대상 조건을 바꾸지 않았나요? | 무효 | 미완료 |
| U04 | CSV의 지표 값이 설계서의 지표 정의대로(노출 이후의 행동, 사용자 단위) 집계되었나요? | 무효 | 미완료 |
| U05 | (집계형 입력만) 집계하기 전 원본에서 빈 값, 같은 그룹에 두 번 나온 단위, 두 그룹에 모두 나온 단위가 없음을 확인했나요? (D-53) | 무효 | 미완료 |
| U06 | (집계형 입력에 왜도 열이 없는 연속형 지표가 있을 때만) 집계하기 전 원본에서, 그 지표 값이 몇몇 큰 값에 좌우되지 않을 만큼 그룹마다 단위가 충분한지(그룹당 단위 수 ≥ 25 × 왜도²) 확인했나요? (D-58) | 무효 | 미완료 |

- 질문은 고정 템플릿이며 LLM이 만들거나 대신 답하지 않는다.
- (a)·(b)·(c) 문구의 정본은 `checks.py`(영어, 한국어는 `text_ko.py`, D-41)이며, `design.md`와 `analyze`가 같은 문구를 쓴다. 이 절의 표는 의미를 설명한다.
- 같은 질문을 `design.md`의 "분석 시 확인 항목"에 미리 적어, 실험 전에 준비하게 한다.
- `--no-input`이거나 입력을 받을 수 없으면 모든 답을 "모름"으로 기록한다.

**(c) v0.1에서 확인할 수 없는 항목:** 판단에 쓰지 않는다. 리포트의 "이 분석이 확인하지 못한 것"에 항상 표시한다.

| 코드 | 항목 |
|---|---|
| N01 | 배정이 실제로 무작위였는지 (SRM은 비율만 확인한다) |
| N02 | `user_id`가 실제 사람 단위로 고유한지 (기기·로그인 변경으로 한 사람이 여러 ID를 가질 수 있다) |
| N03 | 그룹 간 간섭, 다른 실험과의 중첩 |
| N04 | 노출 로깅이 정확한지 (실제로 변형을 본 사용자만 포함됐는지) |
| N05 | 봇·내부 트래픽이 걸러졌는지 |
| N06 | 일시적 반응(novelty), 계절성, 외부 이벤트의 영향 |

**타당성 상태:** 무효에 해당하는 항목이 하나라도 있으면 `invalid`, 없고 미완료에 해당하는 항목이 있으면 `incomplete`, 모두 통과하면 `valid`다. (c) 항목은 상태에 영향을 주지 않는다.

#### 6.7.3 의사결정 가이드

위에서부터 처음 해당하는 규칙 하나로 정한다.

| 순서 | 조건 | 코드 | 표시 문구 |
|---|---|---|---|
| 1 | 타당성 ≠ 충족, 또는 Primary outcome = `not_testable` | `HOLD` | 판단 보류 — 이 결과로 의사결정하지 않는다 |
| 2 | Primary = `degradation`, 또는 binary Guardrail 중 하나라도 `degradation` | `DO_NOT_LAUNCH` | 출시 비권장 |
| 3 | Primary = `improvement` | `LAUNCH_CANDIDATE` | 출시 검토 후보 — 최종 결정은 사용자 |
| 4 | 그 외 (Primary = `not_significant`) | `NO_CLEAR_BENEFIT` | 개선 근거 없음 — 효과가 없다는 증명은 아니다 |

불변 조건 (§9.5 테스트로 보장):

- `LAUNCH_CANDIDATE` ⇒ 타당성 충족 ∧ Primary `improvement` ∧ Guardrail `degradation` 없음
- 계획 표본 미달(V02 실패)이면 Primary 결과와 상관없이 `HOLD`
- 권장 기간 전에 가져온 결과(V03 실패)이면 U01 답과 상관없이 `HOLD` (D-62)
- 사용자 확인 항목에 "모름"이 하나라도 있으면 `HOLD`
- 어떤 판단도 "성공", "출시하라", "효과 입증" 같은 단정 표현으로 렌더링하지 않는다

`NO_CLEAR_BENEFIT`의 근거: 신뢰구간 전체가 (−MDE_abs, +MDE_abs) 안이면 "MDE 이상의 효과가 있을 가능성은 낮다", 아니면 "효과가 없다는 증거가 아니다"를 넣는다.

**현재까지의 방향 (D-42).** `HOLD`이고 지표가 계산됐고 Primary outcome이 `not_testable`이 아니면 `Decision.provisional`을 채운다. 판단은 바꾸지 않는다.

| 항목 | 규칙 |
|---|---|
| 방향 | Primary 중간 outcome: `improvement` → 개선 쪽, `degradation` → 악화 쪽, `not_significant` → 개선인지 악화인지 말할 수 없음("효과가 없다는 증거는 아니다"를 붙인다) |
| 진행률 | min(대조군 수 / n_c, 처리군 수 / n_t) |
| 무효일 때 | 방향보다 먼저 "무효로 판정돼 데이터가 치우쳤을 수 있고 이 방향은 틀릴 수 있다"를 쓰고, 판단하려면 원인을 바로잡고 다시 실험하라고 쓴다 |
| 미완료이고 진행률 < 1일 때 | 방향이 개선·악화이면 "계획 표본 전에 본 결과는 우연히 유의하게 보일 확률이 유의수준보다 크다"(peeking)를 붙이고, 판단하려면 계획 표본까지 계속하거나, 계속할 수 없으면 재실험을 검토하라고 쓴다 |
| 미완료이고 진행률 ≥ 1일 때 ("모름"이나 V03) | 방향만 쓴다. 할 일은 기본 다음 행동(§6.7.5)이 말한다 |

#### 6.7.4 Guardrail 해석 원칙

- **유의하지 않음 ≠ 안전함.** 표본 크기는 Primary 기준이라 Guardrail에는 충분한 검정력이 없다. 리포트는 Guardrail마다 최대 악화 폭(§6.5)을 보여 주고, 그 폭을 받아들일 수 있는지는 사용자가 판단하게 한다.
- **다중 비교:** Guardrail k개를 각각 α로 검정하면, 실제 차이가 없어도 하나 이상이 우연히 유의하게 나올 확률이 최대 k×α까지 커진다. v0.1은 보정하지 않는다. 악화를 놓치는 것보다 거짓 경보가 덜 위험하므로 출시 비권장 쪽으로 기우는 것을 택한다. 리포트에 k와 k×α를 표시한다. binary Guardrail이 `GUARDRAIL_WARN_COUNT`(3)개를 넘으면 설계 단계에서 경고한다(D015).
- **검정할 수 없는 Guardrail**(근사 조건 미충족)과 **분석 미지원 Guardrail**(`unsupported`)은 `LAUNCH_CANDIDATE`의 "출시 전 확인 필요" 목록에 올린다.
- 비열등성 검정은 후속 버전이다(§16).

#### 6.7.5 기본 다음 행동

`report.py`가 LLM 없이도 출력한다. 해당하는 행을 모두 보여 준다.

| 상황 | 기본 다음 행동 |
|---|---|
| `HOLD` — 품질 검사 FAIL | 표시된 데이터 문제를 원본에서 고친 뒤 다시 분석한다 |
| `HOLD` — SRM | 배정·로깅 로직을 점검한다. 이 결과는 쓰지 않는다 |
| `HOLD` — 사용자 확인 "아니요" | 설계대로 실행되지 않은 실험이다. 재실험을 검토한다 |
| `HOLD` — 계획 표본 미달 | 계획 표본까지 실험을 계속한다. 중간 결과로 결론 내리지 않는다(peeking) |
| `HOLD` — 권장 기간 전에 가져옴 (V03) | 권장 기간이 지날 때까지 실험을 계속한 뒤 결과를 다시 가져와 분석한다. 그 전에 본 결과로 결론 내리지 않는다(peeking) |
| `HOLD` — 사용자 확인 "모름" | 해당 항목을 확인한 뒤 다시 분석한다 |
| `HOLD` — Primary 검정 불가 | 표본이 작아 검정을 신뢰할 수 없다. 데이터가 더 필요하다 |
| `HOLD` + 중간 관측에서 `degradation` | 요약에 악화 신호를 강조한다. 중간 결과는 거짓 경보일 수 있지만, 피해가 우려되면 실험 중단 여부는 사용자가 판단한다 |
| `DO_NOT_LAUNCH` | 출시하지 않는다. 원인을 분석한다. Guardrail 악화가 원인이라면 트레이드오프를 감수할지 명시적으로 결정하고 기록한다 |
| `LAUNCH_CANDIDATE` | "출시 전 확인 필요" 목록(Guardrail 최대 악화 폭, 검정 불가·미지원 Guardrail, 확인하지 못한 항목, 신뢰구간 하한의 비즈니스적 의미)을 검토한 뒤 사용자가 결정한다 |
| `NO_CLEAR_BENEFIT` | 신뢰구간 범위를 확인한다. MDE보다 작은 효과는 감지하지 못했을 수 있다. 가설을 다시 검토한다 |

구현 세부 (W3-5, `analysis.py`. 확인 항목 문구와 `Check` 만들기는 `checks.py`):

- `analyze(spec, loaded, quality, answers, analyzed_at) -> AnalysisResult`. 확정(`designed`)되고 계획이 있는 spec만 받고, 답은 U01~U04에 대한 `yes`·`no`·`unknown`이다. 빠진 답은 `unknown`, 그 밖의 코드나 값은 `ValueError`다.
- 품질 검사가 하나라도 FAIL이면 SRM·지표를 계산하지 않고, V01·V02는 `skipped`, U 항목은 묻지 않은 것(`skipped`)으로 기록한다. V03은 데이터를 읽지 않아 그대로 검사한다(D-62).
- `decide(spec, validity, metrics) -> Decision`은 §6.7.3 규칙만 본다. Secondary는 판단에 쓰지 않는다. `NO_CLEAR_BENEFIT`의 MDE는 계획의 절대 효과 크기 `|p_t − p_c|`다.
- `HOLD`의 근거와 다음 행동은 해당하는 원인마다 하나씩 넣는다(품질 FAIL, SRM, "아니요", 계획 표본 미달, 권장 기간 전에 가져옴, "모름", Primary 검정 불가). 지표가 계산됐고 Primary나 Guardrail이 `degradation`이면 `Warning:`으로 시작하는 근거와 다음 행동을 더한다(S13). 리포트 요약은 이 근거를 강조한다.
- `before_launch`·`reasons`에는 숫자를 넣지 않는다. 숫자 서식은 리포트(§10.3)에서만 정하고, 최대 악화 폭 같은 값은 리포트의 표에서 보여 준다.
- `data.py`(pandas)는 `analyze` 안에서 import한다(`checks.py`는 타입 표시에만 쓴다). `cli.py`가 명령을 등록하려고 `cli_analyze.py`를 import해 모든 CLI 명령이 `analysis.py`를 불러오므로, 분석하지 않는 명령이 pandas 로딩 시간(약 0.7초)을 내지 않게 한다.

### 6.8 상수 (`config.py`)

임계값과 기본값은 이 표와 `config.py`에만 둔다. 코드에 숫자를 직접 쓰지 않는다.

| 상수 | 값 | 용도 |
|---|---|---|
| `DEFAULT_ALPHA` | 0.05 | 유의수준 기본값 |
| `DEFAULT_POWER` | 0.80 | 검정력 기본값 |
| `DEFAULT_TREATMENT_SHARE` | 0.5 | 배정 비율 기본값 |
| `DEFAULT_TRAFFIC_FRACTION` | 1.0 | 실험 포함 비율 기본값 |
| `ALPHA_RANGE` | (0, 0.2] | 허용 범위 |
| `POWER_RANGE` | [0.5, 0.99] | 허용 범위 |
| `MIN_DURATION_DAYS` | 7 | 최소 권장 기간 |
| `DURATION_ROUNDING_DAYS` | 7 | 기간 올림 단위 |
| `MAX_RECOMMENDED_DAYS` | 56 | 이보다 길면 경고 |
| `MDE_GRID_RELATIVE` | (0.02, 0.05, 0.10, 0.15, 0.20, 0.30) | MDE 트레이드오프 표 |
| `SRM_P_THRESHOLD` | 0.001 | SRM 판정 기준 |
| `MIN_CELL_COUNT` | 10 | 정규 근사 조건 |
| `MIN_UNITS_FOR_MEAN` | 30 | 평균·비율 검정의 그룹당 최소 단위 수(§6.5.3, D-56) |
| `SKEW_SAMPLE_FACTOR` | 25 | 평균·비율 검정의 근사 조건: 그룹당 단위 수 ≥ 이 값 × 왜도²(Cochran 1977, §6.5.3, D-56) |
| `EXAMPLE_VALUES_SHOWN` | 5 | 품질 검사 실패 때 보여 주는 예시 값의 최대 개수(Q04의 잘못된 값, Q06의 교차 배정 ID는 터미널에만) |
| `GUARDRAIL_WARN_COUNT` | 3 | binary Guardrail이 이보다 많으면 다중 비교 경고(D015) |
| `AGENT_MAX_TURNS` | 30 | 설계 대화 최대 턴 |
| `AGENT_MAX_TOOL_CALLS_PER_TURN` | 8 | 턴당 최대 도구 호출 |
| `AGENT_MAX_CONSECUTIVE_TOOL_ERRORS` | 3 | 연속 도구 오류 허용 횟수 |
| `LLM_OUTPUT_MAX_RETRIES` | 1 | LLM 해석이 검사(§5.6)에 실패했을 때 다시 요청하는 횟수 |
| `DEFAULT_MODEL` | `gpt-6-luna` | 기본 모델(D-34). `EXPCOPILOT_MODEL`이나 `--model`로 바꾼다 |
| `LLM_REASONING_EFFORT` | `none` | Chat Completions에서 tool calling을 쓰려면 필요한 값(D-34) |
| `LLM_TIMEOUT_SECONDS` | 60 | LLM 요청 1번을 기다리는 상한(초). SDK 기본 재시도 2번은 그대로 둔다(D-36) |
| `LLM_MAX_OUTPUT_TOKENS` | 4000 | LLM 응답 1번의 출력 토큰 상한, `max_completion_tokens`로 보낸다(D-36) |
| `DEFAULT_LANGUAGE` | `en` | `EXPCOPILOT_LANG`이 없을 때 실험이 없는 출력의 언어(D-41) |
| `DAYS_PER_WEEK` | 7 | 주 단위 신규 대상 수를 하루 평균으로 바꿀 때 나누는 수(D-43) |
| `DAYS_PER_MONTH` | 30 | 월 단위 신규 대상 수를 하루 평균으로 바꿀 때 나누는 수(D-43, 사용자 결정) |
| `BASELINE_GRID` | (0.05, 0.10, 0.20, 0.30, 0.50, 0.70) | 기준 비율을 모를 때 실현 가능성 표의 행(D-44) |
| `HORIZON_GRID_DAYS` | (14, 28, 56, 91, 182, 364) | 실현 가능성 표의 기간 후보: 2주, 4주, 8주, 3개월, 6개월, 1년(D-44) |
| `FEASIBILITY_MIN_UNITS_PER_GROUP` | 100 | 실현 가능성 표가 시작하는 기간: 그룹마다 이만큼 모이는 가장 짧은 기간(D-44) |
| `UI_PORT` | 8765 | `expcopilot ui`의 기본 포트(D-51) |
| `UI_POLL_SECONDS` | 25 | 화면이 새 이벤트를 기다리는 최대 시간(초, D-51) |
| `UPLOAD_CHUNK_BYTES` | 1048576 | 화면이 보낸 CSV를 서버가 한 번에 읽어 쓰는 크기(바이트, 1 MiB, D-54) |
| `FETCH_CHUNK_ROWS` | 10000 | `expcopilot fetch`가 DB에서 한 번에 받아 CSV로 쓰는 행 수(D-61) |
| `TRANSCRIPT_WIDTH` | 100 | `conversation.md`에 확정 단계 설계 화면을 적을 때의 폭(문자 칸, D-37) |

---

## 7. 설계 검증 규칙

`design.validate_design(spec)`이 결정론적으로 검사한다(규칙은 `validation.py`에 묶음별 함수로 있다). ERROR가 하나라도 있으면 확정할 수 없고 `validate`는 종료 코드 1을 낸다.

- `validate_design`은 spec에 들어 있는 `plan`을 믿지 않고 입력값에서 직접 계산한다. 손으로 고친 spec에 낡은 계산 결과가 남아 있어도 잘못 판정하지 않는다.
- `design.recompute(spec)`는 `plan`과 `validation`만 다시 계산하는 순수 함수다(시각은 바꾸지 않는다). 계획은 D002~D005 오류가 없을 때만 계산한다. D001·D006은 표본 크기와 무관하므로 계획은 계산하되 확정은 막는다.
- 메시지는 무엇이 문제이고 어떻게 고치는지를 함께 쓴다(예: D005 목표 전환율 → "Use a smaller MDE"). 문구는 D-41에 따라 요청 언어(영어·한국어)를 따른다.

| 코드 | 심각도 | 조건 |
|---|---|---|
| D001 | error | 변형이 control 1개 + treatment 1개가 아님 |
| D002 | error | Primary 지표가 정확히 1개가 아님 |
| D003 | error | Primary 지표의 `type`이 `binary`·`continuous`·`ratio`가 아님 (v0.3 전에는 `binary`만, D-56) |
| D004 | error | 필수 입력 누락: `baseline_rate`(이항 Primary) 또는 `baseline_mean`·`baseline_sd`(연속형·비율 Primary, D-56), `mde`, `mde_type` |
| D005 | error | 입력값 범위 위반: baseline ∈ (0,1), α ∈ `ALPHA_RANGE`, 검정력 ∈ `POWER_RANGE`, treatment_share ∈ (0,1), traffic_fraction ∈ (0,1], daily·weekly·monthly_eligible_users ≥ 1, p_t ∈ (0,1), mde > 0 |
| D006 | error | 지표 이름 또는 variant key 중복 |
| D007 | warning | 신규 대상 수(하루·주·월) 미입력 → 기간을 계산할 수 없음 |
| D008 | info | 필요 기간이 최소 기간보다 짧아 권장 기간을 7일로 늘림 |
| D009 | warning | 권장 기간 > `MAX_RECOMMENDED_DAYS` → MDE 또는 트래픽 재검토 권장 |
| D010 | warning | Guardrail 지표 없음 |
| D011 | warning | 가설 필드(`change`, `population`, `exposure_trigger`)가 비어 있음 |
| D012 | info | `unsupported` 지표 있음 → 수동 확인 필요 |
| D013 | info | α 또는 검정력이 기본값과 다름 |
| D014 | info | treatment_share ≠ 0.5 → 같은 검정력에 필요한 총 표본이 늘어남 |
| D015 | warning | binary Guardrail이 `GUARDRAIL_WARN_COUNT`개 초과 → 다중 비교로 거짓 경보가 늘어남(§6.7.4) |
| D016 | warning | 이 실험으로 내릴 결정(`context.decision`)이 비어 있음 (D-40) |
| D017 | warning | 측정 기간(`measurement_window`)이 비어 있음 (D-40) |
| D018 | error | 신규 대상 수가 하루·주·월 중 둘 이상에 적혀 있음 → 하나만 남김 (D-43) |
| D019 | warning | 기준 비율이 사용자 가정값(`assumed`) → 실제 비율이 다르면 감지할 수 있는 효과가 달라짐, 분석 때 대조군 관측 비율과 비교 (D-49) |
| D020 | warning | 배정 기록이 어디에 남는지(`assignment_source`)가 비어 있음 → 결과 데이터에 단위마다 그룹을 넣을 수 있는지 실험 전에 확인 (D-55) |
| D021 | warning | binary 지표의 데이터 출처(`data_source`)가 비어 있음 → 해당 지표 이름을 알림 (D-55) |
| D022 | error | 비율 지표의 분모 열(`denominator_column`)이 없음 (D-56) |
| D023 | warning | 과거 데이터의 왜도로 본 근사 조건(§6.5.3)이 계획 표본보다 큼 → 계획대로 모아도 Primary를 검정하지 못할 수 있음 (D-57) |
| D024 | warning | 지표 이름, `column`, `denominator_column`에 공백이나 기호가 있음 → CSV 열 이름으로 쓰기 어려움, 해당 이름을 알림 (D-59) |

---

## 8. 데이터 입력과 품질 검증

### 8.1 입력 형식

**사용자 단위 (정본):** 사용자 1명당 1행. 지표 컬럼 값은 `0/1` 또는 `true/false`(대소문자 무시).

```csv
user_id,variant,signup,clicked_button,had_error
u00001,A,0,1,0
u00002,B,1,1,0
```

**집계형 (Should):** 그룹당 1행. `users`는 그룹 사용자 수, 지표 컬럼은 전환한 사용자 수.

```csv
variant,users,signup,clicked_button,had_error
A,14800,1480,5210,148
B,14760,1640,5390,151
```

- 형식 판별(`--format auto`): `users` 컬럼이 있고 사용자 컬럼이 없으면 집계형, 그 외는 사용자 단위.
- 지표 컬럼: spec의 `metric.column`(없으면 `metric.name`).
- 연속형 지표(D-56)는 그 열에 단위별 숫자, 비율 지표는 `metric.column`(분자)과 `denominator_column`(분모)에 단위별 숫자를 둔다. 숫자는 `pd.to_numeric`으로 읽고 무한·NaN·숫자가 아닌 글자는 Q04 실패다. 천 단위 쉼표는 받지 않는다.
- 집계형의 연속형 지표(D-58)는 `<열>_mean`, `<열>_sd`(필수), `<열>_skew`(선택). 비율 지표가 있는 설계는 집계형을 받지 않는다(Q01).
- 집계형의 `users`는 그룹의 배정 단위 수이고, 지표 열은 그중 1인 단위 수다. 배정 단위가 사용자가 아니어도(D-38) 열 이름은 `users`다.

### 8.2 로딩

- 인코딩: `--encoding`이 없으면 `utf-8-sig`(BOM 처리)로 읽고, 실패하면 `cp949`로 다시 읽은 뒤 경고한다. 둘 다 실패하면 `--encoding`을 안내한다(한국어 Windows Excel의 CSV 저장 기본값 대응).
- 모든 컬럼을 문자열로 읽은 뒤 명시적으로 변환한다. pandas의 타입 추론에 맡기지 않는다.
- 입력 파일의 SHA-256, 행 수, 인코딩, 형식을 `AnalysisResult.input`에 기록한다.
- 큰 파일(D-60): 파일을 통째로 메모리에 올렸다가 다시 디코딩하지 않고 pandas가 파일에서 직접 읽으며, 해시는 파일을 흘려 읽어 계산한다. 설계에 필요한 열만 읽는다(형식 판별은 머리줄 전체). 행 수는 읽은 행의 수 그대로다.

### 8.3 품질 검사

| 코드 | 검사 | 결과 |
|---|---|---|
| Q01 | 필수 컬럼 존재 (사용자·그룹·지표 컬럼) | 없으면 FAIL |
| Q02 | `user_id`·`variant`·지표 컬럼 결측 | 하나라도 있으면 FAIL (0으로 간주하지 않음) |
| Q03 | spec에 없는 variant 값 | 있으면 FAIL |
| Q04 | 지표 값이 이진값이 아님 | 있으면 FAIL |
| Q05 | 같은 그룹 안에서 `user_id` 중복 | 있으면 FAIL. 이벤트 단위 데이터로 보이며 사용자 단위로 집계해야 한다고 안내 |
| Q06 | 두 그룹에 모두 속한 `user_id` (교차 배정) | 1명이라도 있으면 FAIL(D-20). 자동으로 제외하지 않는다. 해당 사용자 수와 가능한 원인(배정 로직, ID 매핑, 로그 결합 오류)을 알리고 원본 수정을 안내한다. 예시 ID는 터미널에만 최대 5개 보여 주고 리포트에는 수만 적는다 |
| Q07 | 사용자가 0명인 그룹 | FAIL |

- 품질 검사 결과는 FAIL이거나 통과뿐이다. 경고로 넘어가는 항목은 없다.
- 정규 근사 조건은 품질 검사가 아니라 통계 결과의 outcome(§6.7.1)에서 다룬다.
- 집계형 입력(D-53)에는 Q01(변형·`users`·지표 열), Q03(설계에 있는 변형이 그룹마다 한 행), Q04 자리에 "`users`와 지표 값이 0 이상 정수이고 전환 수 ≤ `users`", Q07(그룹마다 `users` > 0)을 적용한다(아니면 FAIL). 빈 값은 정수가 아니어서 Q04, 빈 변형 값은 Q03으로 잡힌다. Q02, Q05, Q06은 `skipped`("집계형에서는 확인할 수 없음")로 기록하고, 대신 사용자 확인 항목 U05를 묻는다(§6.7.2).

구현 세부 (W3-3·W3-4, `data.py`):

- `load_csv(path, encoding=None, user_col="user_id") -> LoadedCsv`(표, `InputInfo`, 경고). 파일 바이트에서 SHA-256(`storage.sha256`)을 구하고, 인코딩은 `utf-8-sig` → `cp949`(경고) 순서다. 컬럼 이름과 값의 앞뒤 공백은 지운다(앞자리 0이 있는 ID는 그대로 남는다). 읽을 수 없거나 비어 있거나 CSV가 아니면 `DataError`다.
- 집계형(D-53, W3에서는 미루고 `DataError`로 안내했다): `load_csv(path, encoding, user_col, lang, data_format="auto")`가 형식을 정해 `InputInfo.format`에 남긴다. `check_quality`는 형식에 따라 검사를 고르고, 집계형에서 확인할 수 없는 코드는 `Quality.not_checkable`에 둔다. `group_counts`는 집계형이면 행의 수를 그대로 쓴다.
- `check_quality(loaded, spec, user_col, variant_col) -> Quality`는 실패한 코드와 사유만 돌려주고, 문구는 `checks.DATA_CHECKS`가 붙인다(`data.py`가 `checks.py`를 import하지 않게). 지표 컬럼은 binary 지표만 본다.
- Q01이 FAIL이면 나머지는 돌리지 않는다(`skipped`). 그 밖의 검사는 서로 독립으로 모두 돌려 문제를 한 번에 보여 준다.
- 예시 값은 `EXAMPLE_VALUES_SHOWN`(5)개까지다(Q03 variant 값, Q04 잘못된 값, Q06 ID). Q06의 ID는 `Quality.cross_assigned_examples`에만 두고 메시지·`analysis.json`·리포트에는 수만 남긴다.
- `group_counts(loaded, spec, quality)`는 품질 검사를 통과한 데이터에서만 그룹별 사용자 수와 지표별 전환 수를 센다. `1`·`true`(대소문자 무시)가 전환이다.
- 연속형·비율(D-56): `metric_groups(loaded, spec, quality)`가 지표 유형마다 그룹 값(`GroupStats`)을 만든다(이항 `stats.group_stats`, 연속형 `stats_means.mean_stats`, 비율 `ratio_stats`, 집계형은 `data_totals.totals_groups`). Q04는 설계에 연속형·비율 지표가 있으면 "0/1 지표는 0/1, 나머지는 숫자, 비율 분모는 음수가 아니고 한 그룹의 합이 0이 아님"을 본다(문구 `checks.NUMERIC_CHECKS`). 집계형에서 왜도 열이 없는 연속형 지표는 `Quality.skew_unknown`에 남아 U06을 묻게 한다.

### 8.4 과거 데이터 (`expcopilot baseline`, D-57)

```csv
user_id,revenue
u00001,0
u00002,12500
```

- 배정 단위 하나당 한 행. ID 열(`--user-col`, 기본 `user_id`)과 Primary 지표의 열(이항·연속형: `metric.column` 또는 이름, 비율: 분자 열과 `denominator_column`)이 있어야 한다. 다른 열은 무시한다.
- 검사: 열이 없음, 빈 값, 이항은 0/1이 아닌 값, 연속형·비율은 숫자가 아닌 값(무한·NaN 포함), ID 중복, 행이 `MIN_UNITS_FOR_MEAN`보다 적음(연속형·비율). 하나라도 있으면 아무것도 기록하지 않고 종료 코드 1이다(추측해서 고치지 않는다).
- 계산: 이항은 전환율, 연속형은 평균·표준편차(자유도 n−1)·왜도, 비율은 비·선형화 표준편차·선형화 값의 왜도(§6.5.2). 결과는 "코드 계산" 표로 보여 준다.
- 기록: `inputs.baseline_rate`(이항) 또는 `baseline_mean`·`baseline_sd`·`baseline_skewness`(연속형·비율)를 `Source.DATA`로, spec의 `baseline_data`에 파일 기록을 남기고 다시 계산해 `spec.json`·`design.md`를 저장한다. 이미 있던 값을 바꾸면 무엇이 바뀌었는지 보여 준다.

---

## 9. 테스트·검증 전략

### 9.1 테스트 계층

| 계층 | 대상 | 방법 | 실행 |
|---|---|---|---|
| 단위 | 모든 모듈 | pytest | 기본 |
| 참조값 | `stats` | 손계산·공개 예시 기준값을 고정 (§6.2, §6.5, §6.6 기준값 포함) | 기본 |
| 교차 검증 | `stats` | statsmodels·SciPy의 대응 함수와 비교 (예: 합동 분산 z-검정, 2×2 카이제곱, 검정력 함수) | 기본 |
| 시뮬레이션 | `stats` | NumPy 벡터화 Monte Carlo, seed 고정: A/A 1종 오류율, 계획 표본에서의 검정력, 신뢰구간 포함률 | 기본 (수 초 이내) |
| 성질 | `stats` | 단조성(MDE↓ → n↑, 검정력↑ → n↑, α↓ → n↑), 그룹 대칭성 | 기본 |
| 최소 감지 효과 | `stats` | 참조값(손계산한 근), SciPy `brentq`로 같은 식을 수치로 푼 값과 비교, `sample_size` 왕복(근에서 다시 구한 표본이 주어진 수 이하), 기간 선택 규칙, 감지 불가 경계(D-44, `tests/test_stats_feasibility.py`) | 기본 |
| 경계 | `stats`, `data` | p=0/1, p_t ≥ 1, 전환 0건, SE=0, 빈 그룹, UTF-8 BOM, CP949 | 기본 |
| Golden | `report` | 고정 입력 → Markdown 스냅샷 비교 (`tests/golden/`). 의도한 변경 뒤에는 `UPDATE_GOLDEN=1`로 다시 만들고, 차이를 검토한 뒤 변경과 함께 커밋한다 | 기본 |
| 문서 일치 | `config` | §6.8 상수 표와 `config.py`의 이름·값 비교 (`tests/test_config.py`) | 기본 |
| 판단 구조 | `analysis` | 판단표 전수 테스트와 시나리오 테스트 (§9.5) | 기본 |
| 리포트 표현 | `report` | 사용자 진술·확인 불가 항목 표시 규칙, 단정 표현 금지 (§9.5, §10.4) | 기본 |
| 출력 언어 | `text`, 렌더링·CLI | 사전의 키와 자리표시자 일치, 코드의 모든 `tr()` 문장과 문구 상수가 사전에 있음(AST 검사), 한국어 golden(`design_signup_ko.md`, `report_scenario_b_ko.md`), 한국어 단정 표현 금지, 한국어 요청의 CLI 출력, `EXPCOPILOT_LANG` (D-41, `tests/test_text.py`) | 기본 |
| Agent 도구 | `agent/tools` | §5.3 evidence 규칙(통과 예시와 우회 시도), 도구별 동작, 잘못된 호출, 순수성, 스키마 (`tests/test_agent_tools.py`) | 기본 |
| Agent 스크립트 | `agent` | `FakeLLMClient`로 도구 호출 순서 재생: 누락 정보 질문, 근거 없는 수치 거부(인용 없음·인용 불일치·단위 혼동·범위 밖), ERROR 시 확정 거부, 한도 초과 시 draft 저장, 해석의 판단 불일치·숫자 포함 시 폐기 (`tests/test_design_agent.py`, 수치 거부 규칙은 `tests/test_agent_tools.py`) | 기본 |
| 개인정보 | `agent/interpret` | LLM에 보내는 payload에 `user_id`와 원시 행이 없음을 확인 (`tests/test_interpret.py`) | 기본 |
| 해석 검사 | `agent/interpret` | `FakeLLMClient`로 판단 불일치 폐기, 숫자·형식 오류 재요청과 폐기, API 오류 처리 (`tests/test_interpret.py`) | 기본 |
| E2E | CLI | Typer `CliRunner` + `FakeLLMClient`: 설계 경로(`design` → `validate`, W2, `tests/test_cli_design.py`), 분석 경로(`analyze`, W3-8, `tests/test_cli_analyze.py`), 전체 경로(`design` → `validate` → `analyze`, 사용자 확인 답은 입력으로 전달, W4-1, `tests/test_e2e.py`) | 기본 |
| 로컬 화면 | `cli_ui`, `cli_ui_design`, `cli_ui_analysis`, `markdown_html` | 포트 0으로 띄운 서버에 `urllib`로 요청: 정적 파일, 목록·설계서, 가짜 LLM으로 새 설계부터 확정까지의 이벤트와 저장 파일, 이어 가기, 멈춤, 409, API 키 없음, `Host`·`Content-Type` 거절. 분석(D-52): 사본 저장과 이름, 검사 통과 때 질문, 화면 분석과 같은 사본·답으로 돌린 CLI `analyze`의 `analysis.json`·`report.md`가 시각만 빼고 같음, 품질 실패 때 질문 없음과 ID 예시는 화면에만, 읽을 수 없는 CSV 422(사본 없음), 확정 전 409, 잘못된 이름·답, 해석 켬·끔·API 키 없음. 데이터 받기(D-54): 원본 바이트, 다른 Host 403·JSON 415, 끊긴 본문 400, 작은 조각으로 받은 사본, 임시 파일이 남지 않음, 집계형과 U05. Markdown 변환과 이스케이프(`tests/test_cli_ui.py`, `tests/test_cli_ui_analysis.py`, `tests/test_markdown_html.py`). JS 화면은 브라우저에서 손으로 확인한다 | 기본 |
| 실패 경로 | CLI | 저장 실패, Ctrl+C, 좁은 인코딩으로 리디렉션한 출력(W4-2, `tests/test_cli_robustness.py`) | 기본 |
| 예제 | `examples/` | 생성 스크립트로 다시 만든 파일이 저장소의 예제와 같은지(W4-3, `tests/test_examples.py`) | 기본 |
| LLM 클라이언트 | `agent/client` | SDK를 흉내 낸 stub으로 요청 형태(`reasoning_effort` 포함), 응답 변환, 오류 메시지, 키 없음, 환경 변수 읽기 확인 (`tests/test_llm_client.py`) | 기본 |
| 구조 | 전체 | §2.3 의존성 규칙 (`tests/test_architecture.py`) | 기본 |
| 실제 LLM | `agent` | `pytest -m llm`, API 키가 있을 때만 수동 실행. 키가 없으면 건너뛴다. 기본 모델이 Chat Completions에서 tool calling을 하는지 확인 (`tests/test_llm_live.py`). 회원가입 시나리오를 고정 대본으로 설계 루프에 넣어 확정까지 가는지, 입력값·계획·지표 구성과 답의 언어를 확인 (`tests/test_design_live.py`, `-s`로 대화 출력). 판단 3가지(`LAUNCH_CANDIDATE`, 중간 관측 `HOLD`, `NO_CLEAR_BENEFIT`)의 해석이 검사를 통과하고 요청 언어로 나오는지 확인 (`tests/test_interpret_live.py`) | 수동 |

### 9.2 허용 오차

| 검사 | 기준 |
|---|---|
| 같은 가정의 독립 계산과 표본 크기 비교 | 정수 일치 (올림 차이 ±1명) |
| 가정이 다른 방법(statsmodels, 귀무가설 합동 분산)과 표본 크기 비교 | 상대 오차 2% 이내. 배정 40~60%, 상대 MDE 10% 이하에서만 적용(D-33) |
| A/A 시뮬레이션 1종 오류율 (20,000회) | \|관측 − α\| ≤ 0.01 |
| 계획 표본 시뮬레이션 검정력 (20,000회) | \|관측 − 목표 검정력\| ≤ 0.015 |
| 신뢰구간 포함률 (20,000회) | \|관측 − (1−α)\| ≤ 0.01 |
| p-value·신뢰구간 경계값 비교 | 절대 오차 1e-9 (같은 공식), 1e-6 (다른 라이브러리) |

교차 검증에 쓸 statsmodels 함수와 그 가정은 W1-3(표본 크기)과 W3-1(검정)에서 확인해 테스트 docstring에 적는다. W1-3: `samplesize_proportions_2indep_onetail`(귀무가설 합동 분산, 대립가설 비합동 분산). W3-1: `test_proportions_2indep`·`confint_proportions_2indep`(`method="wald"`, 두 그룹 분산을 따로 추정하는 Wald 검정과 구간으로 우리 방법과 같다), SRM은 `proportions_ztest`(귀무가설 비율의 분산, 두 그룹이면 z² = χ²). W3-2: `confint_proportions_2indep`(`method="log"`, `compare="ratio"`, 비율 로그의 델타 방법 구간)에서 1을 빼면 상대 개선 신뢰구간과 같다. 시뮬레이션 검사는 검정 함수가 생기는 W3-1에서 한다. 위 기준을 바꾸면 이 표를 먼저 고친다.

### 9.3 테스트 원칙

- 테스트는 네트워크에 접근하지 않는다. 실제 LLM 테스트는 `llm` 마커로 분리해 기본 실행에서 제외한다.
- 무작위성이 있는 테스트는 seed를 고정한다.
- 모든 통계 함수는 참조값 테스트와 교차 검증 또는 시뮬레이션 테스트를 하나 이상 가진다.
- 버그를 고치면 회귀 테스트를 먼저 추가한다.
- CLI 출력을 검사하는 테스트는 ANSI 스타일 코드를 지운 뒤 비교한다. GitHub Actions에서는 Typer가 색상 출력을 강제한다. 로컬에서는 `GITHUB_ACTIONS=true`로 같은 조건을 재현할 수 있다.
- 재현성 테스트: 같은 입력과 같은 사용자 확인 답으로 `analyze --no-llm`을 두 번 실행하면 `analysis.json`이 타임스탬프를 빼고 같아야 한다.

### 9.4 CI

- GitHub Actions, `ubuntu-latest`와 `windows-latest`, Python 3.11.
- 단계: `uv sync --locked` → `uv run ruff check` → `uv run ruff format --check` → `uv run pytest`.
- W1-1에서 설정해 처음부터 Windows 호환성을 확인한다.
- ruff는 `docs/`를 검사하지 않는다. 문서 안의 Python 코드 블록은 실행되지 않는 의사 코드다.

### 9.5 판단 구조 테스트

**판단표 전수 테스트:** 타당성(충족·미완료·무효) × Primary outcome(4) × Guardrail 상태(Guardrail 없음·악화 없음·악화 있음·검정 불가) = 48개 조합을 모두 만든다. 그리고 §6.7.3 규칙과 불변 조건이 맞는지 확인한다.

**시나리오 테스트:** 고정 fixture CSV와 사용자 확인 답으로 실행한다.

| ID | 상황 | 기대 결과 |
|---|---|---|
| S01 | 계획 표본 도달, 사용자 확인 모두 "예", Primary 유의한 개선, Guardrail 악화 없음 | `LAUNCH_CANDIDATE`. "악화가 없다는 증거가 아님" 문구와 최대 악화 폭 표시 |
| S02 | 계획 표본 미달 + Primary p < α (§6.5 중간 관측 기준값) | `HOLD`. 통계 결과 제목이 "중간 관측 결과 (참고용, 의사결정 근거 아님)"이고 출시 관련 문구 없음 |
| S03 | 계획 표본 미달 + Primary 유의하지 않음 | `HOLD` (`NO_CLEAR_BENEFIT`이 아님) |
| S04 | 표본 경계: 두 그룹이 정확히 계획값 / 한 그룹이 1명 부족 | V02 통과 / V02 실패 → `HOLD` |
| S05 | 교차 배정 사용자 1명 | Q06 FAIL → 무효, 통계 결과 미계산, `HOLD` |
| S06 | SRM (계획 50:50, 실제 52:48 수준) | V01 실패 → 무효, `HOLD`, "신뢰할 수 없는 결과 (참고용)" 표시 |
| S07 | `--no-input` (모든 답 "모름") + Primary 유의한 개선 | 미완료 → `HOLD` |
| S08 | U03에 "아니요" | 무효 → `HOLD` |
| S09 | Primary 유의한 개선 + Guardrail 유의한 악화 | `DO_NOT_LAUNCH` |
| S10 | Primary 유의한 악화 | `DO_NOT_LAUNCH` |
| S11 | Primary 유의하지 않음, 타당성 충족 | `NO_CLEAR_BENEFIT`. "효과가 없다는 증거가 아님" 또는 MDE 배제 문구 |
| S12 | Primary 근사 조건 미충족 | `HOLD` |
| S13 | 중간 관측 + Guardrail 유의한 악화 | `HOLD` + 요약에 악화 신호 경고 |
| S15 | 연속형 Guardrail(매출)이 유의하게 줄어듦 (D-56) | `DO_NOT_LAUNCH` |
| S16 | 연속형 Guardrail이 매우 치우쳐 근사 조건 미충족 (D-56) | 그 지표 `not_testable`, 리포트에 필요한 단위 수, 출시 전 확인 목록에 직접 확인 |
| S14 | 집계형 입력 (D-53) | Q02·Q05·Q06 `skipped`, U05 질문 추가, 같은 수의 사용자 단위 데이터와 통계 결과·판단이 같음 |
| S19 | DB에서 가져온 결과, 사용자 확인 모두 "예", Primary 유의한 개선 (D-62) | 확정 + 권장 기간보다 1초 이르거나 확정 전에 가져옴: V03 실패 → 미완료, `HOLD`와 V03 근거 / 정확히 확정 + 권장 기간: V03 통과, `LAUNCH_CANDIDATE` / 직접 올린 CSV: V03 없음 / 품질 FAIL이어도 V03은 검사 / 확정 시각 없음: `skipped` |

**리포트 표현 테스트:**

- 사용자 진술(U) 항목이 "확인됨/검증/통과" 표현과 함께 렌더링되지 않는다.
- 확인 불가(N01~N06) 항목이 모든 리포트에 나타난다.
- 템플릿 출력에 단정 표현(목록은 테스트에 정의)이 없다.

**해석 테스트:** 숫자가 들어 있는 해석은 다시 요청하고, 그래도 숫자가 있으면 해석 섹션을 생략한다. `decision_echo` 또는 `validity_echo`가 다르면 생략한다.

---

## 10. 산출물 형식

### 10.1 `design.md`

1. 제목, 실험 id, 상태(draft/designed), 확정 일시
   - 이 설계서를 읽는 법: 부분마다 누가 썼고 무엇으로 확인했는지(D-48)
2. 최초 요청 원문
3. 상황과 결정 (D-40)
4. 가설: 변경 내용, 대상, 노출 시점, 기대 효과, H0/H1
5. 변형(A/B) 설명, 배정 단위와 측정 기간 (D-38, D-40)
6. 지표: 역할·유형·정의·바람직한 방향, v0.1 분석 지원 여부
7. 설계 입력값: 값, 출처(사용자 인용 / 사용자 가정 인용(D-49) / 시스템 기본값). 신규 대상 수가 주·월 단위면 하루 평균을 파생값으로 함께 적는다(D-43)
8. 표본 크기와 기간: 결과, 방법, 가정
9. 종료 기준
10. 결과 데이터 준비 (D-55): 실험하는 동안 남길 기록(배정: 단위 ID·변형·들어오는 시점·기록 위치, 지표: 정의·측정 기간·기록 위치), 분석용 CSV의 열(이름·내용·값)과 첫 줄, 집계형 CSV 대안과 U05, 데이터는 종료 기준을 채운 뒤 한 번 뽑는다는 안내
11. 분석 시 확인 항목: 데이터로 확인할 항목(Q01~Q07, V01, V02, 그리고 "`expcopilot fetch`로 가져온 결과만"을 붙인 V03(D-62)), 분석 때 사용자에게 물을 질문(U01~U04, 그리고 "집계형 CSV로 분석할 때만"을 붙인 U05), v0.1이 확인하지 못하는 항목(N01~N06)
12. 검증 결과 (D 코드별)
13. 위험과 대응, 미결 질문, 가정 목록
14. 재현 정보: 도구 버전, schema_version

- `design_report.render_design(spec)`가 만든다. spec만으로 결정되는 순수 함수이며, 도구 버전도 실행 중인 버전이 아니라 spec의 `plan.computed_with`를 쓴다.
- 사용자 텍스트의 `|`와 줄바꿈은 표가 깨지지 않게 바꾼다. 문구는 D-41에 따라 요청 언어(영어·한국어)를 따른다.
- 데이터 출처는 결과 데이터 준비 섹션의 기록 표에만 적는다(지표 표에 열을 더하지 않는다). 비어 있으면 "아직 적지 않음"이다(D-55).
- 이 설계서를 읽는 법(D-48): 데이터 출처는 AI가 정리하는 부분에, 결과 데이터 준비의 형식(열·첫 줄·집계형 대안)은 코드가 만드는 부분에 넣는다.

### 10.2 `report.md`

1. 요약: 의사결정 가이드 문구, 타당성 상태, Primary 결과 한 줄 (템플릿)
2. 실험 정보: spec 요약, 계획 표본, 종료 기준
3. 실험 타당성
   - 데이터로 확인한 항목 (Q01~Q07, V01, V02, DB에서 가져온 결과면 V03)
   - 사용자 진술 (U 코드, "검증 아님" 표시)
   - 이 분석이 확인하지 못한 것 (N01~N06, 항상 표시)
4. 통계 결과: 제목은 §6.7.1 규칙을 따른다. Primary, Guardrail(최대 악화 폭, k와 k×α), Secondary("탐색적"), 분석 미지원 지표. 기준 비율이 가정값이면 Primary 표 아래에 가정과 관측 비교(D-50)
5. 의사결정 가이드: 코드와 표시 문구, 근거, (`LAUNCH_CANDIDATE`이면) 출시 전 확인 필요 목록, (`HOLD`이고 `provisional`이 있으면) 현재까지의 방향 (결론 아님) (D-42). 요약에도 방향 한 줄을 넣는다
6. 방법과 가정: 검정 방법, α, 양측, 신뢰수준, 공식 요약, 고정 표본 설계의 해석 제한
7. AI 해석 (검토 필요): LLM 출력 (`--no-llm`이거나 검사에 실패하면 생략)
8. 다음 행동: §6.7.5 기본 행동 + LLM 제안
9. 재현 정보: 도구 버전, 입력 파일 SHA-256, (입력 옆에 `.fetch.json`이 있으면) 가져온 시각·연결 정보·쿼리 SHA-256 앞 12자(D-61), spec 경로, 실행 명령, 사용자 확인 답과 시각

구현 세부 (W3-6, `analysis_report.render_report(result, spec, *, spec_path, command)`. 통계 결과 섹션은 `report_results.py`):

- 문구는 요청 언어(D-41)를 따른다. 아래는 영어 문구다. 판단은 `analysis.DECISION_LABELS`(§6.7.3 표시 문구), 데이터 항목은 passed/failed/not run, 사용자 진술은 yes/no/don't know/not asked("Your statements (not verified by the data)" 아래), 확인 불가 항목은 "Not checked"로 쓴다.
- 통계 결과 표: 대조군·처리군(전환율, 전환 수/사용자 수), 차이와 신뢰구간(pp), 상대 개선과 신뢰구간, p-value, 결과. Guardrail 표에는 최대 악화 폭 열을 더하고, 검정할 수 없으면 `-`다. 품질 검사가 FAIL이면 숫자 없이 "Not computed"만 쓴다.
- 요약 줄은 Primary 결과 한 줄과 `Warning:` 근거(있을 때)다.
- 집계형 입력(D-53)으로 타당성이 충족이면, 요약과 타당성 섹션의 설명은 `VALIDITY_TEXT` 대신 `VALID_FROM_TOTALS`(합계로 할 수 있는 검사만 통과, 빈 값·중복·교차 배정은 확인 못 함, U05는 진술)다. 건너뛴 Q02·Q05·Q06은 "not run"과 이유를 적는다.
- golden 파일은 `tests/golden/report_scenario_b.md`(시나리오 B, 입력 경로와 도구 버전은 고정값)다.
- 표현 테스트는 시나리오 8개의 리포트 전부에서 단정 표현(테스트의 `OVERCLAIMS` 목록)이 없고, U 행이 확인 표현과 함께 나오지 않으며, N01~N06이 항상 있는지 본다.

### 10.3 렌더링 원칙

- Python 문자열 템플릿으로 렌더링한다(Jinja 등 템플릿 엔진을 쓰지 않는다).
- 숫자 서식은 한 곳(`report.py`)에서 정한다. 전환율은 소수 둘째 자리 %, 차이는 %p, p-value는 유효숫자 2자리(0.0001 미만은 `< 0.0001`).
- W1-5에서 만든 형식 함수: `rate`(0.1 → `10.00%`), `points`(0.01 → `+1.00 pp`), `relative`(0.1 → `+10.0%`), `count`(14749 → `14,749`). 영어 출력(O-2 제안)이라 %p 대신 `pp`를 쓴다.
- 연속형·비율 지표(D-56): 값은 `number`(절댓값 1 이상은 천 단위 쉼표와 소수 둘째 자리, 1 미만은 유효숫자 4자리, 0은 `0`), 차이는 `signed`(부호 붙인 같은 형식)다. `metric_value`·`metric_change`가 지표 유형으로 고른다. 그룹 칸은 `52,341.20 (n = 4,000)`이다.
- 한국어 출력(D-41): 차이는 `+1.00%p`, 기간은 `21일`, 수는 배정 단위가 사용자면 `14,749명`, 다른 단위면 `고객사 160`처럼 단위 이름 뒤에 숫자를 쓴다(단위마다 다른 단위 명사를 추측하지 않는다). 역할(Primary·Guardrail·Secondary)은 README.ko와 같이 영어로 쓰고, 상태값은 한국어(초안·확정, 충족·미완료·무효, 오류·경고·참고)로 쓴다.

### 10.4 표현 규칙

확인하지 않은 사실을 확인한 것처럼 쓰지 않는다(D-23). 문구는 D-41에 따라 영어·한국어로 구현하되 의미는 이 규칙을 따른다.

| 대상 | 쓰는 표현 | 쓰지 않는 표현 |
|---|---|---|
| (a) 데이터로 확인한 항목 | 확인됨 / 통과 / 실패 | — |
| (b) 사용자 확인 항목 | "사용자 진술: 예 / 아니요 / 모름" | 확인됨, 검증됨, 통과 |
| (c) 확인 불가 항목 | "확인하지 못함" (모든 리포트에 표시) | 생략, 문제없음 |
| 의사결정 가이드 | §6.7.3의 표시 문구만 | 성공, 출시하라, 효과 입증 등 단정 표현 |
| 유의하지 않은 결과 | 개선 근거 없음, 효과가 없다는 증거는 아님 | 효과 없음, 안전함 |
| 미완료·무효일 때의 통계 결과 | §6.7.1의 참고용 제목 | 결론, 최종 결과 |
| 판단 보류 때 데이터가 가리키는 쪽 | "현재까지의 방향 (결론 아님)"과 주의 문구 (D-42) | 잠정 결론, 결론, 효과 입증 |

---

## 11. 단계별 구현 순서

앞 단계가 끝나야 뒤 단계가 의미를 가지도록 순서를 정했다. 기능마다 결정론적 부분을 먼저 만들고 LLM을 나중에 붙인다(설계: 5 → 6~8, 분석: 9~12 → 13).

| 순서 | 작업 | 선행 조건 | 주차 |
|---|---|---|---|
| 1 | 저장소 골격, CLI 골격, CI | — | W1 |
| 2 | `config.py`, `models.py`의 ExperimentSpec 관련 모델 | 1 | W1 |
| 3 | `stats`: 표본 크기, 기간, MDE 표 | 2 | W1 |
| 4 | `sample-size` 명령 | 3 | W1 |
| 5 | `design.py`(recompute, validate) + `validate` 명령 + `design.md` 렌더링 | 3 | W2 |
| 6 | `agent/client.py` + `tests/fakes.py` | 2 | W2 |
| 7 | `agent/tools.py` + evidence 검증 | 5, 6 | W2 |
| 8 | `agent/design_agent.py` + `design` 명령 + 설계 경로 E2E → **M1** | 7 | W2 |
| 9 | `stats`: z-검정, 신뢰구간, SRM, 근사 조건 | 2 | W3 |
| 10 | `models.py`의 분석 결과 모델, `data.py`: 로딩, 품질 검사 | 2 | W3 |
| 11 | `analysis.py`: 통계 결과 → 실험 타당성 → 의사결정 가이드 | 9, 10 | W3 |
| 12 | `report.md` 렌더링 | 11 | W3 |
| 13 | `agent/interpret.py` | 6, 11 | W3 |
| 14 | `analyze` 명령 (사용자 확인 질문 포함) | 12, 13 | W3 |
| 15 | 전체 E2E, 안정화 | 8, 14 | W4 |
| 16 | 예제, 문서, 릴리스 | 15 | W4 |

---

## 12. 4주 로드맵

추정은 작업일(1일 ≈ 5~6시간) 기준이다(O-1). 우선순위는 §12.5 기준을 따른다. 끝낸 작업은 ID 옆에 ✅를 붙이고, 확인하지 못한 부분은 표 아래 진행 메모에 적는다.

### 12.1 1주 차 — 프로젝트 구조, ExperimentSpec, 표본 크기 계산

| ID | 작업 | 추정 | 우선순위 |
|---|---|---|---|
| W1-1 ✅ | uv 프로젝트(src 레이아웃), `pyproject.toml`(엔트리포인트 `expcopilot`), Typer 골격과 `--version`, ruff·pytest 설정, `.gitignore`, LICENSE(MIT, D-29), GitHub Actions CI(Ubuntu·Windows) | 0.5일 | Must |
| W1-2 ✅ | `config.py` 상수(§6.8), `models.py`의 ExperimentSpec 관련 모델(§3.2), JSON 저장·로드 왕복 테스트 | 1일 | Must |
| W1-3 ✅ | `stats`: 표본 크기·기간 + 참조값·교차 검증·성질 테스트 | 1.5일 | Must |
| W1-4 ✅ | `stats`: MDE 트레이드오프 표 (§6.4) | 0.5일 | Should |
| W1-5 ✅ | `sample-size` 명령: Rich 표, `--json`, `--decrease` (`--table`은 W1-4와 함께) | 0.5일 | Must |
| — | 버퍼. 남으면 W2-1 → W3-1 순서로 앞당긴다 | 1일 | |

진행 메모:

- W1-1 (2026-10-24): 로컬(Windows, Python 3.11.17)에서 `uv sync --locked`, `ruff check`, `ruff format --check`, `pytest`가 통과했다. 첫 CI 실행은 두 OS 모두 실패했다. 원인은 GitHub Actions에서 Typer가 Rich 색상 출력을 강제해, `--help` 테스트의 문자열 비교가 ANSI 코드에 막힌 것이다. 테스트가 ANSI 코드를 지우고 비교하도록 고쳤고, Node 20 지원 종료 경고에 따라 `actions/checkout@v5`, `astral-sh/setup-uv@v7`로 올렸다. 로컬에서 `GITHUB_ACTIONS=true`로 실패를 재현하고 수정 후 통과를 확인했다. 수정 후 CI(커밋 `2d68902`)는 Ubuntu·Windows 모두 통과했다(사용자가 Actions에서 확인).
- W1-2 (2026-10-24): `config.py`(§6.8 상수 17개), `models.py`(§3.2 모델) 작성. 테스트: 한국어 텍스트를 포함한 spec의 UTF-8 JSON 파일 왕복, 기본값 출처, 알 수 없는 필드·다른 schema_version·시간대 없는 시각 거부, §6.8 표와 `config.py` 일치. 로컬에서 일반 조건과 `GITHUB_ACTIONS=true` 조건 모두 통과했다. 이 변경의 CI(커밋 `e16498b`)는 통과했다(사용자가 Actions에서 확인).
- W1-3 (2026-10-24): `stats.py`에 `target_rate`, `sample_size`, `duration` 작성. SciPy(런타임)와 statsmodels(개발) 추가. 테스트 113개: 참조값 6개 정수 일치(감소 방향, 30:70 배정, α 0.01·검정력 0.9 포함), 목표 검정력을 내는 최소 표본, statsmodels 교차 검증 72개 조합(D-33 범위), 단조성, 균등 배정 대칭, 잘못된 입력 거부, 기간 계산(부동소수점 경계 포함). 구현 중 MDE 방향(D-32)과 교차 검증 범위(D-33)를 정했다. 로컬에서 일반 조건과 `GITHUB_ACTIONS=true` 조건 모두 통과했다. CI(커밋 `1b2bd7d`)는 통과했다(사용자가 Actions에서 확인).
- W1-4 (2026-10-24): `stats.mde_tradeoff`와 결과 모델 `MdeOption` 작성. 각 행은 `sample_size`·`duration`을 그대로 재사용한다. 테스트 10개: PROJECT_OVERVIEW.md §7.1 예시 표 6행과 정확히 일치(개요의 예시 수치를 코드로 확인), 후보가 config 격자에서 옴, 직접 호출과 같은 결과, 목표 전환율이 1 이상인 행 제외, 감소 방향, 기간 없음, 트래픽 비율 반영, 잘못된 기준값 거부. 로컬에서 일반 조건과 `GITHUB_ACTIONS=true` 조건 모두 통과했다. CI(커밋 `0d296b1`)는 통과했다(사용자가 Actions에서 확인).
- W1-5 (2026-10-24): `sample-size` 명령(`--json`, `--decrease`, `--table` 포함)과 `report.py`의 숫자 형식 함수 작성, `rich`를 직접 의존성으로 명시. Typer 0.27에는 열린 구간 옵션이 없어 열린 구간은 명령 안에서 검사한다(§4.2). 테스트 17개: 완료 조건 명령의 출력, JSON 결과와 입력 출처, 명시한 기본값의 출처, 절대 MDE, 감소 방향, 기간 없음, 56일 초과 경고, `--table` 6행, 사용법 오류 8가지(종료 코드 2), 불가능한 목표 전환율(종료 코드 1). 실제 명령도 실행해 출력을 확인했다. 오류 문구는 계산 쪽 문장이라 W4-2에서 다듬는다. 로컬에서 일반 조건과 `GITHUB_ACTIONS=true` 조건 모두 통과했다. CI(커밋 `c557d5c`)는 통과했다(사용자가 Actions에서 확인).
- **1주 차 작업(W1-1~W1-5)을 모두 마쳤다.** 완료 조건 4개를 모두 채웠다.

완료 조건:

- [x] `uv run expcopilot sample-size --baseline 0.10 --mde-rel 0.10 --daily-users 2000`이 그룹당 14,749명, 필요 15일, 권장 21일을 출력한다 (W1-5, 실제 실행과 `tests/test_cli_sample_size.py`)
- [x] §6.2 기준값을 재현하고, §9.2의 표본 크기 교차 검증 허용 오차를 만족한다 (W1-3, `tests/test_stats_sample_size.py`)
- [x] ExperimentSpec을 JSON으로 저장했다 불러오면 같은 객체가 된다 (W1-2, `tests/test_models.py`)
- [x] CI가 Ubuntu·Windows에서 통과한다 (2026-10-24, 커밋 `2d68902`, 사용자가 Actions에서 확인)

### 12.2 2주 차 — 실험 설계 Agent, 지표 추천, 설계서 생성 (마일스톤 M1)

| ID | 작업 | 추정 | 우선순위 |
|---|---|---|---|
| W2-1 ✅ | `design.py`: `recompute`, `validate_design`(§7) + `validate` 명령(`--confirm`, `--yes`) | 1일 | Must |
| W2-2 ✅ | `report.py`: `design.md` 렌더링(분석 시 확인 항목 포함, §10.1) + golden 테스트 | 0.5일 | Must |
| W2-3 ✅ | `agent/client.py`, `tests/fakes.py`, 기본 모델 결정, API 키 없음 처리 | 0.5일 | Must |
| W2-4 ✅ | `agent/tools.py`: 도구 스키마·핸들러, evidence 검증(§5.3) + 테스트 | 1일 | Must (`mde_tradeoff`는 Should) |
| W2-5 ✅ | `agent/design_agent.py`, `prompts.py`, `design` 명령: 루프, 한도, draft 저장·재개, 확정 단계 | 1일 | Must |
| W2-6 ✅ | 실제 LLM으로 회원가입 시나리오 프롬프트 튜닝(`llm` 마커 테스트), 설계 경로 E2E, README 초안(설치와 설계 기능 사용법) | 1일 | Must |

진행 메모:

- W2-1 (2026-10-24): `design.py`(`recompute`, `validate_design`, `primary_metric`), `storage.py`(spec 읽기·쓰기), `validate` 명령 작성. `sample-size`와 확정 전 요약이 같은 입력 표를 쓰도록 정리했다(동작 변화 없음). 테스트 48개: D001~D015 각 규칙과 심각도(28가지 상황, D015 경계 2개), 계획 계산 조건, 순수성·결정성, 낡은 plan 무시, 감소 방향, 기간 없음, 메시지의 수정 안내, `validate`의 읽기 전용 동작, ERROR 시 종료 코드 1, `--confirm` 확정·거절·차단, `--yes` 단독 사용, 읽을 수 없거나 형식이 틀린 파일, 알 수 없는 필드 이름 안내. LLM 없이 직접 작성한 spec을 `validate --confirm --yes`로 확정·저장하는 것까지 확인했다(`design.md`는 W2-2). 실제 명령도 실행해 출력과 저장 파일을 확인했다. 로컬에서 일반 조건과 `GITHUB_ACTIONS=true` 조건 모두 통과했다. CI(커밋 `7ed794b`)는 통과했다(사용자가 Actions에서 확인).
- W2-2 (2026-10-24): `report.render_design`과 분석 시 확인 항목 문구(`analysis.py`의 Q01~Q07·V01·V02, U01~U04, N01~N06) 작성, `validate --confirm`이 `design.md`도 저장하도록 연결. golden 파일(`tests/golden/design_signup.md`)은 생성 후 직접 검토했다. 검토 중 통계 가정 목록의 제목을 "Statistical assumptions"로 바꿔 아래쪽 설계 가정 섹션과 구분했다. 테스트 7개 추가와 `validate` 테스트 보강: golden 일치, 섹션 순서, 확인 항목 전부 포함, 오류가 있는 draft, 기간 없음, 표 깨짐 방지, 결정성, 확정 시에만 design.md 생성. 실제 명령도 실행해 생성된 파일을 확인했다. 로컬에서 일반 조건과 `GITHUB_ACTIONS=true` 조건 모두 통과했다. CI(커밋 `2c67a91`)는 통과했다(사용자가 Actions에서 확인).
- W2-3 (2026-10-24): `agent/client.py`(`OpenAIClient.complete`, `Reply`, `ToolCall`, `LLMError`, `MissingApiKeyError`), `tests/fakes.py`(`FakeLLMClient`), `config.DEFAULT_MODEL`·`LLM_REASONING_EFFORT`·`model_name` 작성, `openai` 의존성 추가. OpenAI 공식 문서를 확인해 보니 최신 모델은 tool calling에 Responses API가 필요해서, 사용자와 D-34(Chat Completions 유지, `gpt-6-luna`)를 정했다. 설치된 openai 3.37.0의 인터페이스를 직접 확인한 뒤 구현했다. 테스트 20개: 요청 형태, 도구가 없을 때 생략, 응답 변환, 대화 메시지 형식, 기본 모델, 키 없음, 키·`OPENAI_BASE_URL` 읽기, 오류 7가지의 안내 메시지, 가짜 클라이언트의 재생·기록·소진, 모델 이름 우선순위, 문자열 상수 문서 일치, §2.3 의존성 규칙. 실제 API 테스트(`-m llm`)는 이 컴퓨터에 `OPENAI_API_KEY`가 없어 실행하지 못했다(건너뜀 확인). 로컬에서 일반 조건과 `GITHUB_ACTIONS=true` 조건 모두 통과했다. CI(커밋 `b59aacf`)는 통과했다(사용자가 Actions에서 확인).
- W2-4 (2026-10-24): `agent/tools.py`(도구 5개의 인자 모델·스키마·핸들러, `execute`, `evidence_problem`) 작성. 입력 허용 범위를 `design.out_of_range`로 꺼내 검증과 도구가 같은 정의를 쓰게 했다(검증 결과는 그대로). evidence 검증은 §5.3 규칙에 더해 잘린 숫자 인용 거부, 한국어 퍼센트 표현, 전각 숫자, 배수 단위 규칙을 정했다(§5.3 구현 세부). 테스트 45개: §5.3 예시를 포함한 통과 12가지와 우회 시도 9가지, 회원가입 시나리오 수치 기록 후 계획 계산, 부분 반영, 단위 혼동, 기본값 변경, 잘못된 값 4가지, 도구별 동작, 잘못된 호출 5가지(계산 도구에 숫자 전달 포함), 순수성, 스키마. 대화 루프 수준의 확인(누락 정보 질문, 한도 초과 시 draft 저장)은 W2-5에서 한다. 로컬에서 일반 조건과 `GITHUB_ACTIONS=true` 조건 모두 통과했다. CI(커밋 `f263238`)는 통과했다(사용자가 Actions에서 확인).
- W2-5 (2026-11-05): `agent/design_agent.py`(대화 루프 `run`, `Session`, `/show` 요약), `agent/prompts.py`(설계 시스템 프롬프트와 최신 설계 context), `design` 명령 작성. `agent/tools.execute`에 slug 고정과 잘못된 호출 표시를 더했다. 루프 규칙은 §5.1 구현 세부, 명령 동작은 §4.2에 적었다. 계획과 달라진 점: 처음에는 `--name`의 형식이 틀리면 `experiment`로 바꾸지 않고 사용법 오류로 했으나(커밋 `7dff491`), 사용자 결정으로 `--name` 자체를 없앴다(D-35). 테스트 24개: 회원가입 시나리오(요청 → 질문 → 수치 기록 → 확정), 매 요청의 프롬프트와 최신 설계, 근거 없는 수치 거부, ERROR가 있으면 확인을 묻지 않음, 거절 사유 전달과 사유의 evidence 인정, 도구 호출·턴 한도, 잘못된 호출 3회 연속, `/show`·`/quit`·입력 끝·Ctrl+C, LLM 오류 전 변경 저장, 확정된 설계를 바꾸면 draft로 복귀, slug 고정, 재개 안내, CLI E2E 10개(확정 파일, 거절 후 draft, 확인 프롬프트에서 입력 끝, `design` → `validate --confirm --yes`, 빈 요청, 키 없음, 변경 없이 종료, LLM 오류 안내, `--spec` 재개, 폴더 접미사). 실제 명령으로 키 없음 안내·파일 미생성·`--help`를 확인했고, Rich가 `[...]`를 서식으로 읽어 `--model` 도움말이 사라지던 문제를 고쳤다. 실제 LLM 대화는 `OPENAI_API_KEY`가 없어 W2-6에서 한다. 로컬에서 일반 조건과 `GITHUB_ACTIONS=true` 조건 모두 통과했다. CI(커밋 `7dff491`, `3f21f03`)는 통과했다(2026-11-06, 사용자가 Actions에서 #14까지 확인).
- W2-6 (2026-11-05): 실제 모델로 회원가입 시나리오를 고정 대본으로 돌리는 `tests/test_design_live.py`(`llm` 마커)를 만들고 결과를 보며 고쳤다.
  - **루프:** 모델이 질문과 도구 호출을 한 응답에 섞어 보내는데, 그 글을 숨기고 진행시키면 사용자 답 없이 답을 지어내 기록하려 했다. 그래서 그 글을 보여 주고 턴을 끝내게 했다(§5.1).
  - **프롬프트:** 언어, Guardrail, 완결된 질문, 기록 시점, `mde_tradeoff` 호출 조건, 앞서 말한 숫자 확인을 더했다(§5.4).
  - **모델 비교(D-34 재검토):** `gpt-6-luna`는 13번 중 대부분 확정까지 갔지만 외국어 섞임 3번, 지어낸 답 기록 시도 약 6번(모두 evidence 검증으로 거부), 질문 없는 메시지 3번, 단위 실수 1번, 내부 메모 노출 1번이 있었다. `gpt-6-sol`은 5번 동안 그런 문제가 없었고, 하루 사용자 수가 중복 없는 사용자 수인지 꼼꼼히 확인했다. 사용자 결정으로 기본 모델은 luna를 유지하고, README에 sol 선택 방법을 적었다.
  - **요청 제한(D-36):** 요청 하나가 10분 넘게 응답하지 않은 일이 있어 요청 시간(60초)과 출력 길이(4000토큰)를 제한했다.
  - **README 초안:** 영어(O-2). 설치, `sample-size`, `design`, `validate`, 모델 선택, 설정, v0.1 범위, 개발 방법, "분석 기능은 개발 중"을 담았다.
  - **설계 경로 E2E:** 로컬 저장소를 임시 경로에 clone하고 커밋 전 변경을 덮어쓴 뒤 README 순서대로 확인했다. `uv sync`(18초), `sample-size`, 실제 LLM으로 `design`(입력 대본으로 확정까지, `spec.json`·`design.md` 생성), `validate`(이슈 없음)이 모두 동작했다.
  - **테스트:** 가짜 LLM 2개(도구 호출과 함께 온 글), 클라이언트 요청 형태·시간 초과 안내 갱신, 실제 LLM 1개.
  - **알려진 한계:** luna에서는 실제 LLM 테스트의 언어 검사가 가끔 실패한다. 첫 질문에서 세 가지를 한 번에 묻기도 한다. 실제 실행 비용은 이번 작업 전체에서 약 0.7달러로 추정한다.
  - **남은 M1 조건:** 사용자가 직접 하는 대화, GitHub에서 받은 clone 재확인, CI. GitHub clone 재확인과 사용자의 직접 대화는 2026-11-06에 마쳤다(M1 체크박스).
  - **대화 자동 기록 (2026-11-06, D-37):** 사용자가 대화를 손으로 복사해 보관해야 하는 불편을 말해서, `design`이 대화를 `conversation.md`에 덧붙이게 했다(§4.2). 테스트 2개 추가(기록 순서, 이어 간 실행이 같은 파일에 쌓임), 기존 테스트 3개 보강(거절 사유, LLM 오류, `--spec`). 실제 모델로 한 번 실행해 기록 형식을 확인했다.
  - 로컬에서 일반 조건과 `GITHUB_ACTIONS=true` 조건 모두 통과했다. CI(커밋 `07acdb8`, `37fbc67`)는 통과했다(2026-11-06, 사용자가 Actions에서 #14까지 확인).

**M1 완료 조건 — 설계 기능만으로 사용할 수 있다.** 분석 기능 없이도 이 상태로 쓸 수 있어야 한다.

- [x] 새로 clone한 저장소에서 README 초안대로 `uv sync` 후 `sample-size`, `design`, `validate`가 동작한다 (2026-11-06, GitHub에서 clone한 커밋 `07acdb8`: `uv sync` 13초, `sample-size`, 실제 LLM으로 `design`(입력 대본으로 확정까지), `validate`(이슈 없음), `uv run pytest` 296개 통과)
- [x] 실제 LLM으로 회원가입 시나리오가 확정까지 진행되어 `spec.json`, `design.md`가 생성된다 (수동. 2026-11-06 사용자가 직접 대화해 확정했다. 처음 대화는 첫 응답 뒤 일부러 나와 draft로 남았고, 이어서 진행해 확정했다. 결과는 그룹당 14,749명, 권장 21일이며, 세 입력 모두 사용자 문장을 근거로 기록되었다. 대화 기록은 저장소에 넣지 않고 로컬 `experiments/`(git 제외)에 `conversation.txt`로 보관한다. 이후 대화는 `conversation.md`에 자동으로 남는다(D-37))
- [x] `design.md` 하나로 실험을 실행할 수 있다: 가설, 지표 정의, 표본 크기·기간, 종료 기준, 분석 시 확인 항목이 모두 들어 있다 (W2-2, golden 파일 검토와 섹션 순서 테스트)
- [x] 스크립트 테스트가 통과한다: 누락 정보 → 질문, 근거 없는 수치 거부(인용 없음·인용 불일치·단위 혼동·범위 밖), ERROR 시 확정 거부, 한도 초과 시 draft 저장 (W2-4 `tests/test_agent_tools.py`, W2-5 `tests/test_design_agent.py`)
- [x] 설계 경로 E2E(`CliRunner` + `FakeLLMClient`): `design` → `validate --confirm --yes` (W2-5, `tests/test_cli_design.py`)
- [x] LLM 없이 직접 작성한 spec으로 `validate --confirm --yes`가 `design.md`를 만든다 (W2-2, `tests/test_cli_validate.py`와 실제 실행)
- [x] 기본 테스트가 네트워크 없이 통과하고 CI가 통과한다 (2026-11-06, 최신 커밋 `37fbc67`까지 CI #14 통과, 사용자가 Actions에서 확인)

**M1 달성 (2026-11-06).** 위 조건을 모두 채웠다. 다음은 3주 차(§12.3)다.
- 이 시점에는 `analyze` 명령을 등록하지 않는다(미완성 명령을 노출하지 않음). README에 "분석 기능은 개발 중"이라고 적는다.

### 12.3 3주 차 — CSV 검증, 통계 분석, 결과 리포트

| ID | 작업 | 추정 | 우선순위 |
|---|---|---|---|
| W3-1 ✅ | `stats`: z-검정, 절대 차이 신뢰구간, SRM, 근사 조건 + 참조값·교차 검증·시뮬레이션(A/A 1종 오류율, 계획 표본 검정력, 신뢰구간 포함률) 테스트 | 1일 | Must |
| W3-2 ✅ | `stats`: 상대 개선 신뢰구간 | 0.25일 | Should |
| W3-3 ✅ | `data.py` 로딩: 인코딩, 형식 판별, 컬럼 매핑 | 0.5일 | Must (집계형은 Should) |
| W3-4 ✅ | `data.py` 품질 검사 Q01~Q07(교차 배정 FAIL 포함), 그룹별 집계 | 1일 | Must |
| W3-5 ✅ | `models.py` 분석 결과 모델(§3.3), `analysis.py`: 통계 결과 → 실험 타당성 → 의사결정 가이드(§6.7), `analysis.json` | 1일 | Must |
| W3-6 ✅ | `report.py`: `report.md`(§10.2), 표현 규칙(§10.4), 기본 다음 행동, golden 테스트 | 0.5일 | Must |
| W3-7 ✅ | `agent/interpret.py`: 해석 호출, 판단 일치·숫자 금지 검사(§5.6) | 0.5일 | Must |
| W3-8 ✅ | `analyze` 명령: 사용자 확인 질문, `--no-input`, `--no-llm` | 0.5일 | Must |

진행 메모:

- W3-1 (2026-11-06): `stats.py`에 `group_stats`, `meets_normal_approximation`, `compare_proportions`(z-검정, Wald 구간, §6.7.1 outcome, Guardrail 최대 악화 폭), `srm_check`를 더하고, `models.py`에 `GroupStats`·`MetricResult`·`SRMResult`(§3.3)를 만들었다. 구현 세부는 §6.5·§6.6에 적었다. `numpy`를 `pyproject.toml`에 명시했다(§15).
  - **테스트 77개:** §6.5 기준값 3개와 §6.6 기준값, statsmodels 교차 검증(검정·구간 7개 조합 × α 3개, SRM 5개), 검정과 구간의 일치, 대칭성, α와 구간 폭, outcome 방향 6가지, 최대 악화 폭 4가지, SE = 0과 근사 조건 미충족, 근사 조건 경계, 잘못된 입력, SRM 탐지·비대칭 배정·잘못된 입력.
  - **시뮬레이션** (20,000회, seed 고정, 각 0.2초): A/A 1종 오류율 0.0502, 계획 표본(14,749명씩) 검정력 0.7973, 신뢰구간 포함률 0.9498·0.9502·0.9484(낮은 전환율·불균형 그룹). 모두 §9.2 허용 오차 안이다.
  - 로컬에서 일반 조건과 `GITHUB_ACTIONS=true` 조건 모두 통과했다. CI(커밋 `4420e30`)는 통과했다(2026-11-07, 사용자가 Actions에서 확인).
- W3-2~W3-6 (2026-11-06, 사용자 요청으로 이어서 진행): 구현 세부는 §6.5(상대 개선 신뢰구간), §8.3(로딩·품질 검사), §6.7.5 아래(판단), §10.2(리포트), 모델 변경은 §3.3, 모듈 구성은 §2에 적었다.
  - **W3-2:** `compare_proportions`가 상대 개선 신뢰구간을 계산한다. 기준값(+4.0%, +18.7%), statsmodels 로그 비율 구간과의 교차 검증, 0건 처리, 시뮬레이션 포함률 0.9501·0.9500·0.9498을 확인했다.
  - **W3-3·W3-4:** `data.py`(`load_csv`, `check_quality`, `group_counts`), `storage.sha256`, `InputInfo`, 상수 `EXAMPLE_VALUES_SHOWN`(§6.8). `pandas`를 명시했다(§15). 집계형 CSV(Should)는 미뤘다. 테스트 20개: 인코딩 4가지, 공백·앞자리 0, 빈 파일, 집계형 안내, Q01~Q07 각각, true/false, 집계 수.
  - **W3-5:** `models.py`에 §3.3 나머지 모델, `analysis.py`에 `analyze`·`decide`·판단 문구·기본 다음 행동. 테스트 72개: 판단표 48개 조합 전수와 불변 조건, 출시 전 확인 목록, MDE 문구 두 갈래, Secondary 무시, 잘못된 답, 시나리오 S01~S13(S04는 경계 2개), 결정성.
  - **W3-6:** `analysis_report.py`의 `render_report`. `report.py`가 400줄을 넘어(§2.3 규칙 5) `report.md` 렌더링을 나누고, 공유 도우미를 공개 함수로 바꿨다. golden 파일은 생성 후 직접 검토해 방법 줄의 중복, 행 수 서식, 단수·복수를 고쳤다. 테스트 48개: golden, 섹션 순서·단정 표현·확인 불가 항목·사용자 진술 표현(시나리오 8개 전부), 타당성별 제목, S01 최대 악화 폭, 중간 관측의 출시 문구 없음과 경고, 품질 FAIL, `NO_CLEAR_BENEFIT` 문구, 검정 불가 행, 해석 섹션, p-value 서식.
  - `analyze` 명령(W3-8) 전이라, 같은 입력을 두 번 넣었을 때 결과가 같은지는 `analyze()` 수준에서만 확인했다.
  - 로컬에서 일반 조건과 `GITHUB_ACTIONS=true` 조건 모두 통과했다. CI(커밋 `2457401`)는 통과했다(2026-11-07, 사용자가 Actions에서 확인).
- W3-7 (2026-11-07): `agent/interpret.py`(`interpret`, `payload`, 도구 `write_interpretation`)와 `prompts.INTERPRET_SYSTEM_PROMPT`를 작성했다. 구현 세부는 §5.6에 적었다.
  - **계획에서 정한 점:** 판단 불일치는 다시 묻지 않고 버리고(§9.5), 숫자·형식 오류는 한 번 다시 묻는다.
  - **테스트 15개:** 통과한 해석 보관과 요청 형태, 판단·타당성 불일치 폐기(재요청 없음), 숫자 5가지(전각 숫자 포함)의 재요청, 숫자 두 번이면 폐기, 지표 이름 속 숫자 허용, 형식 오류·도구 호출 없음의 재요청과 폐기, API 오류, payload 구성과 개인정보(교차 배정 ID 포함).
  - **실제 LLM** (`gpt-6-luna`, `tests/test_interpret_live.py`): `LAUNCH_CANDIDATE`, 중간 관측 `HOLD`, `NO_CLEAR_BENEFIT` 세 경우를 3번씩 돌려 9번 모두 검사를 통과했다. 해석은 요청 언어(한국어)로 나왔고 숫자와 단정 표현이 없었다. `HOLD`에서는 결론을 내리지 않았고, 유의하지 않은 결과를 효과 없음·안전함으로 쓰지 않았다.
  - CLI 연결(해석 실패 시 경고 출력, `--no-llm`)은 W3-8에서 한다.
  - 로컬에서 일반 조건과 `GITHUB_ACTIONS=true` 조건 모두 통과했다. CI(커밋 `f809af2`)는 통과했다(2026-11-07, 사용자가 Actions에서 확인).
- W3-8 (2026-11-07): `analyze` 명령을 `cli_analyze.py`에 만들었다. 동작은 §4.2 구현 세부에 적었다.
  - **CLI 분리:** `cli.py`가 400줄을 넘어(§2.3 규칙 5) `design` 명령을 `cli_design.py`로 옮겼다. `cli.py`는 433줄이다. 두 명령 모듈은 `cli.py` 끝에서 import해 앱에 등록하고, 테스트가 바꿔 끼우는 `cli._llm_client`를 모듈 경로로 부른다. `tests/test_architecture.py`의 Core 목록에서 `cli*` 모듈을 뺐다.
  - **계획과 달라진 점:** `--format`은 집계형 입력(Should)을 구현할 때 더한다(§4.2). `design`의 키 없음 안내에 `analyze --no-llm`을 넣었다(§4.3).
  - **실제 실행에서 찾은 문제:** PowerShell이 파이프로 넘긴 입력 앞에 BOM(U+FEFF)을 붙여 첫 답 `y`가 거부되고 답이 한 칸씩 밀렸다. 회귀 테스트를 먼저 추가하고, 답을 읽을 때 BOM을 지우게 고쳤다.
  - **테스트 16개:** CSV에서 리포트까지, `--no-input`, 답 해석과 다시 묻기, BOM, 입력 끝, 품질 FAIL(질문 없음, ID는 터미널에만), `draft` 거부, 읽을 수 없는 CSV와 집계형 CSV, CP949 경고, `--out`, 리포트의 실행 명령과 답, 같은 입력의 같은 결과, 해석 저장, 키 없음, 해석 폐기.
  - **실제 실행:** 사용자가 확정한 설계(`experiments/20261105-signup-button-design`, 읽기만 함)에 맞춘 시나리오 B CSV로 `analyze`를 실제 LLM 해석까지 실행했다. `LAUNCH_CANDIDATE`가 나왔고, 한국어 지표 이름이 리포트에 그대로 나왔으며, 해석은 검사를 통과했다(결과는 scratch 폴더에 저장).
  - 로컬에서 일반 조건과 `GITHUB_ACTIONS=true` 조건 모두 통과했다. CI 결과는 아직 확인하지 않았다.

완료 조건:

- [x] §6.5·§6.6 기준값을 재현하고, §9.2의 시뮬레이션 허용 오차를 만족한다 (W3-1, 상대 개선 신뢰구간은 W3-2)
- [x] §9.5 판단표 전수 테스트와 시나리오 S01~S13이 통과한다 (W3-5. S14는 집계형을 구현하지 않아 없다)
- [x] §9.5 리포트 표현 테스트와 해석 테스트가 통과한다 (리포트 표현은 W3-6, 해석은 W3-7)
- [x] 같은 입력과 답으로 `analyze --no-llm`을 두 번 실행하면 `analysis.json`이 타임스탬프를 빼고 같다 (W3-8, `tests/test_cli_analyze.py`)
- [x] API 키가 없거나 LLM 해석이 실패해도 리포트가 생성된다 (W3-8)
- [x] UTF-8 BOM, CP949 CSV를 읽는다 (W3-3)
- [x] LLM payload에 `user_id`와 원시 행이 없다 (W3-7, `tests/test_interpret.py`)

### 12.4 4주 차 — E2E 테스트, 안정화, 오픈소스 공개

| ID | 작업 | 추정 | 우선순위 |
|---|---|---|---|
| W4-1 ✅ | 전체 E2E 테스트(`CliRunner` + `FakeLLMClient`): `design` → `validate` → `analyze`(사용자 확인 답 포함) | 1일 | Must |
| W4-2 ✅ | 안정화: API 키 없음, 네트워크 오류, 잘못된 파일·경로, Ctrl+C, 오류 메시지 품질, Windows 경로·인코딩 점검 | 1일 | Must |
| W4-3 ✅ | `examples/`: 고정 seed 데이터 생성 스크립트, 시나리오별 CSV(개선, 효과 없음, 표본 미달, SRM, 교차 배정, Guardrail 악화), 예제 spec과 산출물 | 0.5일 | Must |
| W4-4 ✅ | README(빠른 시작, LLM 없이 쓰기, 통계 방법과 한계), `README.ko.md`, CONTRIBUTING, CHANGELOG | 1일 | Must (`README.ko.md`는 Should) |
| W4-5 | 새 환경 설치 검증(Windows·Linux, 가능하면 macOS), `v0.1.0` 태그, GitHub Release | 0.5일 | Must |
| — | 버퍼 | 1일 | |

진행 메모:

- W4-1~W4-4, W4-5 일부 (2026-11-07, 사용자 요청으로 이어서 진행):
  - **W4-1:** `tests/test_e2e.py`. 대화 설계 → `validate` → `analyze`(답과 AI 해석 포함) 전체 경로와, API 키 없이 직접 쓴 spec → `validate --confirm` → `analyze --no-llm` 경로.
  - **W4-2:** 실제로 건드려 찾은 문제 세 가지를 고쳤다. (1) 저장할 수 없는 경로에서 트레이스백 → 경로와 이유를 알리고 종료 코드 1(`analyze`·`validate`·`design`). (2) `analyze` 질문 중 Ctrl+C → "Nothing was saved"와 종료 코드 130. (3) 한국어 Windows에서 출력을 파일로 리디렉션하면 판단 문구의 "—"에서 `UnicodeEncodeError` → 시작할 때 stdout·stderr를 표시할 수 없는 문자만 `?`로 바꾸게 했다(§4.4). 테스트 5개(`tests/test_cli_robustness.py`).
  - **W4-3:** `examples/generate.py`(고정 seed)가 확정된 예제 spec·`design.md`, 6개 시나리오 CSV, 시나리오별 `analysis.json`·`report.md`를 만들고 시나리오마다 기대한 판단이 나오는지 확인한다. 저장소 크기를 줄이려고 MDE를 상대 20%로 잡아 계획 표본이 그룹당 3,839명이다(전체 약 0.7MB). 예제를 만들다 "p = < 0.0001" 표시 버그를 찾아 회귀 테스트와 함께 `report.p_phrase`로 고쳤다.
  - **W4-4:** README(빠른 시작, 단계별 사용법, API 키 없이 쓰기, 통계 방법, v0.1의 한계, 설정), `README.ko.md`(Should), `CONTRIBUTING.md`, `CHANGELOG.md`.
  - **W4-5 (일부):** 버전을 `0.1.0`으로 올렸다. 로컬 저장소 clone에 커밋 전 변경을 덮어써 README 빠른 시작을 재현했다. `uv sync` 포함 2분 23초였고(목표 5분, 이 컴퓨터가 평소보다 크게 느린 상태), 같은 clone에서 테스트 581개가 통과했다. Linux·macOS는 CI(Ubuntu)로만 확인한다.
  - **CI 실패 (커밋 `03154b8`, 사용자 보고):** 로그는 직접 보지 못했다. 원인으로 확인한 것은 예제 산출물의 입력 경로가 OS 경로 형식으로 기록된 점이다. Windows에서 만든 `examples\signup\...`가 Ubuntu에서 다시 만든 `examples/signup/...`와 달랐다. 경로를 `/`로 기록하게 고치고 예제를 다시 만들었다. 같은 문제를 잡는 테스트를 추가했고(이전 파일로는 실패함을 확인), OS 수학 라이브러리의 마지막 자리 차이로 실패하지 않도록 예제 JSON의 실수는 상대 1e-12까지 같게 본다. 수정한 커밋 `4b0ff39`의 CI(#20)는 Ubuntu·Windows 모두 통과했다(2026-11-07, 사용자가 Actions에서 확인).
  - **저장소 공개:** 보류한다(사용자 결정, 2026-11-07). 기준 문서 §9의 "공개 저장소" 기준은 공개할 때 채운다. 태그와 릴리스는 비공개 저장소에서도 만들 수 있다.
  - **실제 LLM 완주 (수동):** 사용자가 VS Code 터미널에서 장바구니 무료배송 배너 실험을 대화로 설계(그룹당 903명, 7일)하고, 연습용 합성 CSV로 분석까지 마쳤다. 분석 결과는 U02에 "아니요"로 답해 판단 보류였고, AI 해석은 검사를 통과했다. 사용자 결정으로 §14.2의 완주 항목을 이것으로 인정했다.
  - **남은 것:** GitHub에서 받은 clone 재확인, `v0.1.0` 태그와 GitHub Release(외부 공개 작업이라 사용자 확인 후).
  - 로컬에서 일반 조건과 `GITHUB_ACTIONS=true` 조건 모두 통과했다. CI 결과는 아직 확인하지 않았다.

완료 조건: §14.2 릴리스 완료 조건을 모두 만족한다.

### 12.5 범위 조정 기준

Must는 PROJECT_OVERVIEW.md §8.1의 **핵심 범위**를 구현 단위로 나눈 것이다. Must를 빼려면 기준 문서 변경 절차(PROJECT_OVERVIEW.md §0.2)가 필요하다.
Should는 §8.1의 **확장 범위**(+ `README.ko.md`)이며, 이 문서 안에서 조정할 수 있다.

| 등급 | 주차 | 항목 |
|---|---|---|
| **Must** (빠지면 v0.1이 아님) | W1 | 저장소·CI, ExperimentSpec, 표본 크기·기간, `sample-size` |
| | W2 | 설계 검증 규칙·`validate`, `design.md`, Agent 도구 4개(`update_experiment`, `set_metrics`, `record_inputs`, `finalize_design`), evidence 검증, `design` 명령, 설계 경로 E2E (M1) |
| | W3 | z-검정·절대 차이 신뢰구간·SRM·근사 조건, 사용자 단위 CSV 로딩, 품질 검사 Q01~Q07, 판단 3층(사용자 확인 질문 포함), `report.md`와 표현 규칙, LLM 해석(판단 일치·숫자 금지 검사), `analyze`(`--no-input`, `--no-llm`) |
| | W4 | 전체 E2E, 안정화, 예제, README, 릴리스 |
| **Should** (일정이 밀리면 이 순서로 뺀다) | — | ① `README.ko.md` → ② 집계형 CSV(+U05) → ③ 상대 개선 신뢰구간 → ④ MDE 트레이드오프 표(+`mde_tradeoff` 도구, `--table`) |
| **Could** (v0.1에 넣지 않음) | — | 사전 설계 없는 분석(D-25), PyPI 배포, spec 템플릿 생성 명령(`init`), 한국어 리포트 템플릿, 분석 실행 이력, 확정 후 spec 변경 감지(해시), CSV 타임스탬프 기반 기간 검증, 원인이 확인된 교차 배정 사용자 제외 옵션, 소표본 정확 검정, M1 시점 pre-release 태그 |

**축소 대상이 아닌 것:** 통계 테스트(참조값·교차 검증·시뮬레이션), 품질 검사 Q01~Q07, SRM과 계획 표본 검사, 판단 3층과 불변 조건(§6.7.3), 리포트 표현 규칙(§10.4), evidence 검증, `--no-llm` 경로.

**체크포인트**

1. **1주 차 종료:** 표본 크기 테스트가 통과하지 않으면 Agent 작업을 시작하지 않는다. 2주 차 첫날을 통계 마무리에 쓴다.
2. **2주 차 종료 (M1):** 실제 LLM 시나리오가 안정적이지 않으면 폴백한다. `design` 명령 인터페이스는 그대로 두고, 고정 순서 질문(위저드) + 가설·지표 제안용 LLM 1회 호출로 바꾼다. evidence 검증과 확정 단계는 유지한다. M1을 채운 뒤 3주 차를 시작한다.
3. **3주 차 중간:** 일정이 밀리면 Should를 위 순서대로 뺀다.
4. **4주 차 시작:** Must가 남아 있으면 버퍼를 쓴다. 그래도 부족하면 릴리스 날짜를 미루는 것이 기본이다. Must를 빼려면 PROJECT_OVERVIEW.md §0.2 절차를 거치며, 통계적 정확성과 데이터 품질 검증 항목은 빼지 않는다.

### 12.6 v0.1.0 이후 보완 후보 (사용자 피드백, 2026-11-07)

`v0.1.0` 태그(커밋 `6ba7541`) 뒤 사용자가 직접 써 보고 준 의견이다. 순서는 "보완 → UI"로 정했고(사용자 확인), 항목별 우선순위와 범위는 아직 정하지 않았다.

| 항목 | 내용 | 범위 판단 |
|---|---|---|
| 한국어 리포트 | `design.md`·`report.md`를 한국어로. 지금은 대화·해석만 한국어라 문서가 섞여 보인다 | §12.5 Could(한국어 리포트 템플릿). O-2를 바꿔 D-41로 정했다(P2) |
| 탐색형 설계 대화 | 지금 대화는 숫자 세 개를 묻고 끝난다. 실제 업무 상황(예: 입점 뒤 첫 수업이 없는 공방에 전화)에서 무엇을 실험할지, 배정 단위(사용자/고객사), 대상과 시점, 무엇을 어떻게 측정할지, 표본이 충분한지, 오염·윤리 위험을 묻고 이끄는 대화가 필요하다 | 핵심 범위 "대화형 설계 Agent"의 품질 보완. 배정 단위가 사용자가 아닌 경우는 §8.2 가정과 맞춰 봐야 한다 |
| 잠정 결론 | 계획대로 진행되지 못해도(부득이한 조기 중단 등) 중간 데이터가 무엇을 가리키는지 잠정 결론을 보여 달라. 지금은 수치는 "참고용"으로 보이지만 요약이 판단 보류만 강조한다 | 판단은 `HOLD` 그대로 두고 표현만 더하는 방향이면 원칙(CLAUDE.md 규칙 5, §10.4) 안이다. D-42로 정했다(P3) |
| 차별점 | 구독형 Claude·ChatGPT와 대화하는 것보다 나은 점이 약하게 느껴진다 | 탐색형 설계 대화가 핵심. 계산·데이터 검사·사전 확정·재현성은 이미 차별점이다 |
| 로컬 화면 | §16 참조 | 기준 문서 변경 필요(§0.2), v0.2 |

**P1 탐색형 설계 대화 (완료, 2026-11-07).** 사용자가 첫 보완으로 골랐다. 결정은 D-38~D-40, 기준 문서 1.2.

- 모델·도구: spec의 새 항목(`context`, `measurement_window`, `risks`), 단위 이름 `randomization_unit`, `update_experiment`가 이 항목들을 받는다. D016·D017 경고.
- 프롬프트: §5.4의 단계별 인터뷰.
- 문서: `design.md`에 새 항목, 설계서·리포트의 수 표현과 확인 항목 문구를 배정 단위로(사용자가 아니면 단위 이름을 그대로 쓴다).
- 확인: 가짜 LLM 테스트, 실제 LLM으로 공방 전화 시나리오.
- 알려진 한계: 하루 신규 대상 수는 사용자가 하루 기준 숫자로 말해야 한다(월 단위 숫자를 모델이 나누면 근거 없는 숫자가 된다).
- 진행 메모:
  - **구현:** `models.ExperimentContext`와 spec의 `context`·`measurement_window`·`risks`, 단위 이름 `randomization_unit`(D-38, D-40), D016·D017 경고, `update_experiment`의 새 인자, 단계별 인터뷰 프롬프트(D-39). 설계서·리포트·CLI 확인 화면의 수 표현은 `report.units`로 단위를 따르고, 확인 항목 문구는 "user id" 대신 "id"로 바꿨다. 종료 기준에 측정 기간 대기를 덧붙이고, CLI 확인 화면에 결정·단위·측정 기간·위험을 보인다. 해석 payload에도 새 항목을 넣었다.
  - **실제 모델 확인(`gpt-6-luna`, 대본 사용자):** 공방 전화 시나리오는 6번 모두 확정까지 갔다(6~8턴). 결정 → 개입·비교군 → 대상·시점·공방 단위 → 측정·가드레일 → 실현 가능성(그룹당 160곳, 161일) → 위험 → 요약 순서였다. 대화를 보며 네 가지를 고쳤다. (1) 모델이 사용자가 말하지 않은 측정 기간을 써 넣어 자유 텍스트 숫자 검사(§5.3)를 더했다. (2) 모집 기간과 측정 기간을 더해 말해서, 둘을 따로 말하고 더하지 않게 했다. (3) 요약과 확정 단계를 한 번에 진행하고 터미널 확인을 동의로 보게 했다. (4) 0/1로 셀 수 있는 가드레일을 검정 불가로 분류해서 binary로 하게 했다. 회원가입 시나리오는 대본이 처치(버튼을 어떻게 바꾸는지)를 말하지 않자 모델이 끝까지 물었다. 의도한 동작이라 대본을 실제 사용자처럼 고쳤고, 고친 대본으로는 2번 모두 확정까지 갔다(4~5턴).
  - **테스트:** 도구(새 항목, 단위, 숫자 검사 3개), `design.md`(단위, 빈 항목 경고), `report.md`(단위), 실제 LLM 공방 전화 시나리오(`tests/test_design_live.py`). golden 2개와 예제를 다시 만들어 검토했다. README 두 개에 단계별 인터뷰와 배정 단위(`--user-col`로 다른 ID 컬럼)를 반영했다.

**P2 한국어 출력 (완료, 2026-11-07).** 결정은 D-41.

- 언어: 요청 원문에 한글이 있으면 한국어. 실험이 없는 출력은 `EXPCOPILOT_LANG`.
- 범위: 문서 세 개(`design.md`·`report.md`·`conversation.md`), JSON에 코드가 쓰는 문장, 터미널 출력 전체(도움말 포함). Typer·Click 틀 문구와 외부 오류 원문은 영어.
- 방식: `text.tr`와 `text_ko.KO`. 영어 출력은 바이트 단위로 그대로다(영어 golden과 예제가 바뀌지 않는다).
- 확인: 사전 완전성 검사, 한국어 golden 2개, 한국어 단정 표현 검사, 한국어 CLI 경로.
- 진행 메모:
  - **구현:** `text.py`(`language`, `tr`, `translator`, `unit_name`)와 `text_ko.py`(문장 약 360개), `config.env_language`·`DEFAULT_LANGUAGE`. 렌더링·검증·분석·데이터 검사·CLI·대화 기록·`/show` 요약·해석 경고·LLM 오류가 모두 `tr`을 거친다. 영어는 그대로라 영어 golden과 예제는 바뀌지 않았다(설계서 golden은 테스트 fixture의 요청을 영어로 바꾼 한 줄만 바뀜). LLM 오류는 `LLMError(template, **values)`로 바꿔 터미널에서 번역한다. 문서에 쓰는 수는 한국어에서 `14,749명`·`고객사 14,749`·`+1.00%p`·`21일`이고, 값 뒤에 붙는 조사(이/가, 을/를, 은/는)는 피했다(테스트로 막음). `cli.py`가 554줄이 되어 `sample-size`를 `cli_sample_size.py`로 옮겼다(276줄). 도움말 순서를 지키려고 `cli.py`에서 `validate`보다 먼저 import한다.
  - **결정하며 정한 것:** 실험이 있는 출력은 `EXPCOPILOT_LANG`를 보지 않는다(같은 spec이면 같은 문서). 테스트 공통 fixture `spec_data`는 요청을 영어로 바꾸고, 한국어 fixture `spec_data_ko`(같은 설계를 한국어로)를 더했다. 해석 실제 LLM 테스트(`tests/test_interpret_live.py`)는 한국어 fixture를 쓴다. `analyze` 질문에 한국어 답(`예`·`네`·`아니요`·`아니오`·`모름`)도 받는다.
  - **테스트:** `tests/test_text.py`(AST로 찾은 모든 `tr` 문장과 문구 상수·모델 값·LLM 오류가 사전에 있고 쓰는 값만 쓰는지, 안 쓰는 사전 항목이 없는지, 조사, 언어 감지, `EXPCOPILOT_LANG`), 한국어 golden 2개(`design_signup_ko.md`, `report_scenario_b_ko.md`)와 섹션 순서·영어 템플릿 잔여·단정 표현·사용자 진술 표시(시나리오 8개), `tests/test_cli_korean.py`(`validate`·`analyze`·품질 실패·미확정 spec·`sample-size`·도움말을 새 프로세스로·언어 우선순위). 한국어 요청을 쓰던 CLI·E2E 테스트는 한국어 출력을 확인하게 바꿨다.
  - **실제 모델 확인(`gpt-6-luna`):** 판단 표시 문구가 한국어로 들어간 해석 payload로 `tests/test_interpret_live.py` 3개 시나리오(출시 검토 후보, 중간 관측 보류, 개선 근거 없음)가 모두 검사를 통과했고, 해석은 한국어였다.
  - **대화 예시 (사용자 요청):** 지어낸 사례(클래스 플랫폼에 입점하고 열흘이 지나도 첫 수업이 없는 공방에 전화)로 `examples/studio_call/`에 실제 `design` 실행 1회(`gpt-6-luna`)의 `conversation.md`·`spec.json`·`design.md`를 넣었다. 사용자 쪽은 사례의 사실 목록을 가진 다른 모델이 묻는 말에만 답했다(미리 쓴 답으로 한 첫 시도는 질문과 답이 어긋나 버렸다). 수치(성공률 30%, 하루 2곳, 15%p)도 지어냈다. 6턴에 확정, 공방 단위, 그룹당 160곳, 161일(D009 경고). 모델 출력이라 다시 만들거나 테스트로 비교하지 않는다. 보면서 찾은 점: 모델이 요약을 대화로 쓰지 않고 바로 확정 단계로 가서, 사용자가 확인한 요약은 터미널에만 보이고 `conversation.md`에는 남지 않는다(후속 후보. 아래 "확정 화면 기록"에서 고쳤다).

**P3 현재까지의 방향 (완료, 2026-11-07).** 결정은 D-42.

- 판단: `HOLD` 그대로. `analysis.decide`가 `Decision.provisional`(방향, 진행률)을 채운다.
- 문서: `report.md` 요약 한 줄과 의사결정 가이드 아래 "현재까지의 방향 (결론 아님)", 터미널 요약 한 줄. 영어·한국어.
- U02 문구를 계획서대로("결과를 보고") 고친다.
- 확인: 판단 테스트(어떤 경우에 생기고 어떤 경우에 없는지), 리포트 표현 테스트(무효 경고, peeking 주의, 단정 표현 없음), 예제와 golden 갱신.
- 진행 메모:
  - **구현:** `models.Provisional`과 `Decision.provisional`, `analysis._provisional`(`decide`가 `HOLD`일 때 채운다), 새 모듈 `interim.py`(리포트 항목·요약·터미널 문장), `report.md`의 요약 한 줄과 "현재까지의 방향 (결론 아님)" 소절, `analyze` 터미널 한 줄, 해석 payload에서 제외, U02 문구, 한국어 문장 15개.
  - **문구:** 신뢰구간이 0을 걸치면 기존 문구와 같이 "효과가 없다는 증거는 아니다"를 쓴다(영어는 "This does not show that the change makes no difference."다. "…no effect."로 끝나는 문장은 부정문이어도 단정 표현 검사에 걸리므로 쓰지 않는다).
  - **예제:** `under_sample`(계획 표본의 52%, 개선 쪽)과 `srm`(무효 경고 뒤 개선 쪽)에 새 소절이 생겼고, 모든 `analysis.json`에 `provisional`이 들어갔다. U02 문구가 바뀌어 golden 4개와 예제 설계서가 한 줄씩 바뀌었다.
  - **테스트:** 판단표 48개 조합 전부에서 `provisional`이 있을 때와 없을 때, 시나리오 S01~S12(진행률, 불명확, 품질 실패·검정 불가는 없음), 리포트(방향·진행률·peeking·할 일, 불명확, 무효 경고 순서, "모름"만일 때, 품질 실패·검정 불가·출시 검토 후보에는 없음, 한국어), `analyze` 터미널 한 줄.

**P4 차별점 강화 (완료, 2026-11-09. 실제 모델 시험 1·2는 아래 진행 메모).** 결정은 D-43~D-48.

- 근거: 2026-11-08 사용자가 `design`을 직접 돌린 기록. 기준 비율을 몰라 숫자가 하나도 나오지 않았고, 한 달 단위로 말한 유입량이 하루 단위로 잘못 기록됐고(실제의 몇 배), 답변에 다른 문자가 섞였고, 끝낼 방법이 없어 "알았어"만 오갔다. 예를 들어 월 13곳이면 30% → 45%(상대 +50%)를 확인하는 데 그룹당 160곳, 약 25개월이 걸린다.
- 사용자가 고른 범위(네 가지 모두): ① 실현 가능성 먼저(D-44) ② 월·주 단위 유입량(D-43) ③ 대화 품질 보완(D-46, D-47) ④ AI 말과 코드 확인 구분(D-45, D-48).
- 확인: 새 통계 함수의 참조값·교차 검증·왕복 테스트, 도구 테스트(기간 단위 기록과 교체, D018, 실현 가능성, 멈춤, 보여 줄 표), 대화 루프 테스트(문자 검사 재요청, 멈춤), CLI 테스트(표 표시와 기록, 멈춤 안내), 설계서 golden 갱신.
- 진행 메모:
  - **구현:** `DesignInputs`에 `weekly_eligible_users`·`monthly_eligible_users`와 `volume_field()`·`daily_eligible()`(설계서 렌더링도 쓰므로 `design`이 아니라 모델에 둔다. `report`가 `design`을 import하면 순환한다), `stats.min_detectable_rate`·`feasibility`, 도구 `feasibility`·`pause_design`, 새 모듈 `agent/tables.py`(보여 줄 표)와 `agent/evidence.py`(§5.3을 `tools.py`에서 옮김), `Session.show`, 종료 `paused`, 답변 문자 검사, 설계서 "읽는 법"과 입력값의 기간 단위·하루 평균 행, 확인 화면의 같은 행, 프롬프트 5단계·규칙, `/show` 요약의 사람이 읽는 입력 이름과 미결 질문, 한국어 문장.
  - **문자 검사 언어:** 요청이 영어여도 사용자가 한국어로 쓰면 한글을 허용한다(영어 spec을 이어 가며 한국어로 대화하는 경우). 처음에는 요청 언어만 보다가 기존 테스트에서 드러났다.
  - **모듈 크기:** `tools.py`는 566줄이 되어 evidence 검증을 나눴고 476줄이다(P4 전 477줄). `design.py` 442줄, `stats.py` 410줄은 `analysis.py`(425줄)처럼 약 400줄로 보고 두었다.
  - **가짜 모델로 본 화면:** 비슷한 예시(월 13곳, 기준 비율 모름)에서 실현 가능성 표는 3·6·12개월 열이고 기준 30%면 1년에 51.51%(+21.51%p)까지만 확인할 수 있다고 나온다. 단위 수가 적은 칸에는 정규 근사 주의 표시가 붙는다.
  - **테스트:** `tests/test_stats_feasibility.py`(참조값, `brentq` 교차 검증 24개, `sample_size` 왕복, 감지 불가 경계, 기간 선택, 하루 평균 1 미만 기간), 도구 10개, 대화 루프 11개, CLI 2개(표 표시·기록, 멈춤), 검증 6개(D007·D018·주·월 단위), 렌더링 2개, 확인 화면 1개. 예제와 설계서 golden 2개가 "읽는 법" 표와 새 null 필드만큼 바뀌었다.
  - **실제 모델 시험 1 (2026-11-09, 사용자 요청):** 사용자 역할은 11-08 사례의 사실 목록을 가진 다른 모델이 맡았다. 잘 된 점: 한 달 단위 유입량을 그대로 기록했고, 기준 비율을 모르자 바로 `feasibility`를 불러 표가 보였고, 선택지 네 가지를 냈고, 다른 문자가 섞이지 않았다. 문제: ① 표 숫자를 다시 옮기다 틀렸다("기준 20%면 3개월에 약 39%", 표는 60.59%)·그룹 수를 직접 더했다 ② 사용자가 "기준 비율을 알 수 없다"고 하자 묻지 않고 멈췄다 ③ 기준 비율을 끝내 모르면 멈추는 것 말고 길이 없다 ④ 멈춤 요약에 D004가 영어 필드 이름으로 겹쳐 나왔다.
  - **시험 1 뒤 수정 (사용자 결정 "가정 기준 비율까지"):** ① 프롬프트·도구 메모에 표 숫자를 다시 쓰지 말고 행·열을 가리키라고 쓰고, 도구 결과에 기간별 합계와 이름을 넣었다(D-45) ② `pause_design`에 동의 인용 `user_agreed`를 받는다(D-47) ③ 가정한 기준 비율(D-49, D019) ④ 요약에서 D004를 뺐다.
  - **실제 모델 시험 2 (2026-11-09):** 같은 사례에 "가정을 권하면 50%로 가정하고, 개선 폭은 표에서 고른다"를 사용자 사실 목록에 더했다. 월 단위 기록 → `feasibility` 표 → 가정 제안 → "50%로 가정"이 `assumed`로 기록되고 D019 → `mde_tradeoff` 표 → 상대 30% 선택 → 계획 표(그룹당 고객사 167, 권장 777일, D009) → 위험 → 확정까지 갔다. 모델은 표 숫자를 다시 쓰지 않고 "12개월 열"처럼 가리켰다. 사용자 결정은 시뮬레이션이 대신했으므로 이 기간이 받아들일 만한지는 실제 사용자가 판단할 일이다.
  - **가정 비율 비교 (2026-11-09, 사용자 선택):** D-50. `analyze`가 가정한 기준 비율과 대조군 관측 비율, 관측 비율에서 감지할 수 있던 변화를 리포트에 쓴다. 테스트 5개(비교 문장과 위치, 측정값이면 없음, 한국어, 관측 비율로 다시 계산한 감지 비율, 품질 실패면 없음). 이 변경으로 `analysis.py` 455줄, `analysis_report.py` 458줄이 되어 §2.3 규칙 5에 따라 나누는 작업을 따로 제안했다.
  - **모듈 나누기 (2026-11-10):** 동작·문구를 바꾸지 않고 약 400줄을 넘은 모듈을 나눴다(§2). `analysis.py` 455 → 343줄(확인 항목·질문 문구와 `Check` 만들기를 `checks.py` 137줄로), `analysis_report.py` 458 → 279줄(통계 결과 섹션을 `report_results.py` 199줄로), `design.py` 455 → 127줄(D001~D019 규칙을 `validation.py` 348줄로), `agent/tools.py` 515 → 312줄(인자 모델·`ToolOutcome`을 `agent/tool_types.py` 123줄로, `mde_tradeoff`·`feasibility`를 `agent/compute_tools.py` 117줄로). 옮긴 함수는 이름의 `_`만 떼었고, `validation.input_issues`는 Primary 지표를 인자로 받아 `design`을 import하지 않는다. `report.py`는 이제 `analysis` 대신 `checks`를 import한다. `stats.py`(410줄)는 앞서처럼 약 400줄로 보고 두었다. 확인: 옮긴 정의 72개가 이름 바꾸기 뒤 원래 AST와 같고 다른 7개는 연결부(모듈 경로, `primary` 인자)뿐이다, LLM에 보내는 도구 스키마가 바이트 단위로 같다, golden·예제·테스트 기대값은 그대로이고, UI-1(D-51) 위로 옮긴 뒤 테스트 791개가 통과한다.
  - **시험 2에서 고친 것:** 확인 화면 기록(폭 100)에서 Rich의 기본 줄넘김이 D019 문장의 한 글자를 "…"로 바꿨다. 긴 글 열(출처·비고·메시지, 코드 계산 표)을 `overflow="fold"`로 바꿔 글자를 버리지 않게 했다(테스트 추가). MDE 표의 일수에 천 단위 쉼표를 넣었다.

**확정 화면 기록 (완료, 2026-11-08).** P2 대화 예시에서 찾은 후속 후보(사용자 확인).

- 문제: 모델이 요약을 대화로 쓰지 않고 바로 `finalize_design`을 부르면, 사용자가 보고 동의한 설계는 터미널에만 있고 `conversation.md`에는 "이 설계를 확정할까요? 예"만 남는다.
- 해결: 프롬프트로 모델에게 요약을 시키지 않고(지켜진다는 보장이 없다), 확정 단계가 화면에 보여 준 설계 요약과 입력 표를 코드가 그대로 텍스트 블록으로 적는다(§5.1, D-37). 거절해서 확정 단계가 여러 번 오면 매번 적는다. 폭은 `TRANSCRIPT_WIDTH`.
- 테스트: 확정 때 블록이 답 앞에 있고 배정 단위·계획·입력 출처·종료 기준을 담는다, 거절 때도 답 앞에 적힌다, 터미널 폭(`COLUMNS`)이 달라도 같은 블록이다.
- 예제: `examples/studio_call/conversation.md`는 실제 모델 실행 기록이라 다시 만들지 않았다. 이 변경 전 기록이라 확정 화면 블록이 없다.

---

### 12.7 v0.2 로컬 화면 (기준 문서 1.3, D-51)

순서는 사용자가 정했다: 설계 화면 먼저, 분석 화면 다음.

- [x] **UI-1 설계 화면:** `expcopilot ui`, 실험 목록, 새 설계·이어 가기 대화(코드 계산 표, 확정·고칠 점, 멈추기), 설계서·대화 기록 보기, `DesignFiles`로 CLI와 같은 저장, 테스트(§9.1 로컬 화면), README.
  - 진행 메모 (2026-11-10):
    - **구현:** `cli_design.py`의 저장·기록 클로저를 `DesignFiles` 클래스와 `new_spec`·`ending_message`·`confirmation_screen`·`fenced`·`markdown_table`로 꺼냈다(CLI 출력과 기록은 그대로, 기존 테스트 통과). 새 `cli_ui.py`(서버, API, 대화 스레드, 화면 문구 22개), `markdown_html.py`, `web/index.html`·`app.js`·`style.css`. 새 의존성 없음. `uv build`로 만든 wheel에 `web/` 파일이 들어가는 것을 확인했다.
    - **테스트:** `tests/test_cli_ui.py` 15개(정적 파일·문구, 새 설계부터 확정까지와 저장 파일, 화면과 CLI의 `conversation.md`가 시각만 빼고 같음, 차례가 아닌 답 409, 멈춤 `quit`·확인 중 멈춤 `interrupted`, 이어 가기, 모델 오류, API 키 없음, 다른 Host 403·JSON 아닌 POST 415, 없는·깨진 spec, 쓰이는 포트, 새로 고침 뒤 다시 붙기, 모델 Markdown의 이스케이프, 끊긴 요청에 traceback 없음), `tests/test_markdown_html.py` 8개.
    - **브라우저 확인 (내장 브라우저, 실제 `gpt-6-luna`):** 목록·설계서·대화 기록 보기, 새 설계 시작과 답 보내기, 대화 중 새로 고침 뒤 다시 붙기, 멈추기와 이어 가기 버튼, 휴대폰 폭(375px)에서 가로 넘침 없음. 확인하면서 고친 것: CSS `display: flex`가 `hidden`을 덮어 "이 설계 이어 가기"가 대화 중에 보이던 것, 모델의 `**굵게**`가 그대로 보이던 것, 새 실험이 대화가 끝나야 목록에 나오던 것, 새로 고치면 대화를 잃던 것, 긴 파일 경로의 가로 넘침, 끊긴 요청의 traceback.
    - **확인하지 않은 것:** 확정 버튼을 실제 모델 대화로 끝까지 누른 경우(가짜 LLM 테스트로만 확인), macOS·Linux 브라우저.
    - **화면 디자인 (2026-11-10, 사용자 결정):** Claude Design 캔버스에서 여러 시안(첫 시안, 노트북형, 대안 세 가지, 채팅형)을 그려 비교했고, 사용자가 "ChatGPT 스타일의 깔끔한 화면"을 골랐다. 회색 사이드바(새 실험, 날짜별 실험 목록), 가운데 한 줄 대화(내 말은 오른쪽 둥근 말풍선, Copilot 말은 말풍선 없는 글), 코드 계산 표는 "코드 계산" 표시가 붙은 카드, 확정은 spec에서 만든 사실·경고와 "확인 화면 전체 보기"가 있는 카드, 아래쪽 둥근 입력창과 데이터 안내 문구, 새 실험은 가운데 질문과 입력창·예시 두 개, 설계서는 표를 둥근 상자에 넣고 목차를 오른쪽에 둔다. 다크 모드 지원. 로고·이름·색은 우리 것이고 다른 회사 디자인을 복제하지 않았다.
    - **디자인에 따른 변경:** `confirm` 이벤트에 `facts`·`warnings`(`cli_ui.confirm_facts`), 화면 문구 정리(32개), `markdown_html`이 표를 `table-wrap`으로 감싼다(넓은 표가 화면 안에서 가로로 스크롤). 가짜 LLM 데모 서버로 시작·표·확정·설계서를 브라우저에서 확인했고, 그때 찾은 좁은 표 열의 글자 단위 줄바꿈을 `word-break: keep-all`로 고쳤다.
- [x] **UI-2 분석 화면:** CSV 선택, 확인 질문(U01~U04) 답변, `--no-llm` 선택, 리포트 보기. UI-1을 써 본 뒤 범위를 정한다.
  - 범위 (2026-11-11, 사용자 결정, D-52): 사용자가 지금은 UI-1을 써 볼 수 없어 써 보기 전에 정했다. 파일 선택으로 고른 CSV를 실험 폴더 `data/`에 사본으로 저장하고, 데이터 검사를 통과하면 질문을 보여 주고, AI 해석은 기본으로 켠다. 시작할 때 `cli_ui.py`(556줄)에서 설계 대화를 `cli_ui_design.py`로 나누고, 분석은 `cli_ui_analysis.py`에 둔다.
  - 진행 메모 (2026-11-11):
    - **구현:** `cli_ui.py`(556 → 399줄)에서 대화 스레드·`confirm_facts`·`ApiError`를 `cli_ui_design.py`(226줄)로 옮겼다(동작 그대로). 에이전트를 부르는 모듈이라 `cli_` 이름을 붙였다(Core는 `agent/`를 import하지 못한다는 `tests/test_architecture.py` 검사가 `cli`로 시작하는 파일만 뺀다). 새 `cli_ui_analysis.py`(157줄): `receive`(base64 해석, `data.parse_csv`로 읽히는지 확인, 사본 저장, 품질 검사, 질문)와 `run`(사본을 다시 읽어 CLI 순서로 분석·해석·저장). `cli_analyze.py`에서 `questions`·`interpreted`(해석 모델 인자 추가)·`save`·`quality_lines`·`summary_lines`·`command`를 꺼내 CLI와 화면이 같이 쓴다(CLI 출력은 그대로). `data.load_csv`는 바이트를 읽는 `parse_csv`를 부르고, `storage.save_bytes`를 더했다. 화면은 `web/analysis.js`(app.js 뒤에 읽음)와 "결과 분석"·"리포트" 보기, 화면 문구 23개.
    - **함께 고친 것:** (1) `markdown_html.inline`이 코드 조각을 먼저 따로 두고 굵게·기울임을 적용한다. 리포트·설계서의 "**변형 `control` (대조군):**"가 `**`째로 보이던 UI-1의 한계였다. (2) POST는 응답하기 전에 본문을 먼저 다 읽는다. 전체 테스트에서 415 테스트가 한 번 실패했다. 읽지 않은 데이터를 남긴 채 연결을 닫으면 응답보다 먼저 연결이 끊길 수 있다. 다른 Host의 POST 403 확인을 더했다.
    - **테스트:** `tests/test_cli_ui_analysis.py` 20개(사본 저장과 이름, 같은 파일은 같은 사본·바뀐 파일은 새 사본, 화면 분석과 같은 사본·답으로 돌린 CLI `analyze`의 `analysis.json`·`report.md`가 바이트 단위로 같음(시각 고정), 품질 실패 때 질문 없음·답 무시·ID 예시는 응답에만, 읽을 수 없는 CSV 422·잘못된 base64 400(사본 없음), 확정 전 409, 잘못된 사본 이름·답 코드·값 5개, 해석 켬·끔, API 키 없음, 다른 열 이름과 리포트 보기, 한국어 질문·요약, 사본 이름 정리 5개). `tests/test_markdown_html.py`에 굵게 안의 코드.
    - **브라우저 확인 (내장 브라우저, 예제 사본, API 키 없음):** 공방 전화 예제로 열 이름이 spec과 다른 CSV(Q01 실패: 질문 없이 "리포트 만들기"), 맞는 CSV(통과, 질문 네 개, 모두 답해야 분석 버튼이 켜짐), U04 "모름"으로 판단 보류와 현재까지의 방향, 모두 "예"로 출시 검토 후보, 리포트 보기, 해석이 빠진 이유 안내. 휴대폰 폭(375px)에서 가로 넘침 없음. 확인하면서 고친 것: 질문 `fieldset`의 테두리가 질문 글과 겹치던 것(라벨 붙은 묶음으로 바꿈), 저장 경로 줄이 줄바꿈되지 않아 휴대폰 폭에서 넘치던 것.
    - **확인하지 않은 것:** 실제 모델로 해석을 넣은 분석(가짜 LLM 테스트로만 확인), 실제 파일 선택 창(브라우저 자동화로는 스크립트로 파일을 넣었다), 큰 CSV(수십 MB)의 업로드 시간, macOS·Linux 브라우저.

### 12.8 데이터 준비와 큰 파일 (2026-11-11)

사용자 결정 (2026-11-11): 큰 CSV와 데이터 연결을 함께 검토했다. 업로드 개선과 집계형 CSV를 먼저 하고, 설계할 때부터 무엇을 수집할지 설계서에 담는다. 데이터 소스 직접 연결은 기준 문서 §8.3의 범위 밖이라 §16에 적었다.

- [x] **DATA-1 화면 업로드 (D-54):** 원본 바이트 전송, 서버의 조각 쓰기와 SHA-256, 읽을 수 없으면 임시 파일 삭제, 거절할 때 남은 본문 읽기, 테스트.
- [x] **DATA-2 집계형 CSV (D-53):** `data.py` 형식 판별·품질 검사·집계, U05, `--format`, 화면, 시나리오 S14, 예제.
- [x] **DATA-3 결과 데이터 준비 (D-55):** spec `assignment_source`·`Metric.data_source`, 도구·프롬프트, D020·D021, `design.md` 섹션(`design_report.py`로 나눔), golden·예제, 실제 모델 시험.
  - 진행 메모 (2026-11-11):
    - **구현:** `data.py`(형식 판별 `data_format`, `_check_totals`, `Quality.not_checkable`, 집계형 `group_counts`), `checks.py`(`TOTALS_CHECKS`, `totals_question`, `user_questions(aggregated)`), `cli_analyze.py`(`--format`, `auto`가 아닐 때만 명령에 적음), `cli_ui.py`·`cli_ui_analysis.py`(`Body`로 조각 읽기, `storage.save_chunks`로 실험 폴더의 숨은 임시 파일에 쓰고 사본 이름으로 바꿈. `storage.save_bytes`는 지움), `web/analysis.js`(파일을 `fetch` 본문으로 그대로), 모델·도구·프롬프트·`validation.py`(D020·D021), `design_report.py`(392줄, `report.py`는 114줄).
    - **계획과 달라진 점:** (1) 집계형으로 낸 "타당성 충족" 결과에 "모든 데이터 검사를 통과했다"고 쓰면 하지 않은 Q02·Q05·Q06까지 통과한 것처럼 읽힌다(CLAUDE.md 규칙 6). 그래서 집계형이면 판단 근거와 리포트의 타당성 문구가 "합계로 할 수 있는 데이터 검사는 모두 통과"라고 쓰고 확인하지 못한 것을 적는다(`analysis_report.VALID_FROM_TOTALS`). 판단 코드는 같다. (2) 실제 모델 시험 1회차에서 사용자가 답하기 전에 `assignment_source`에 "미정", "배정 기록 위치는 확인 필요"를 넣었고, 사용자가 말하지 않은 지표 출처를 먼저 적었다(나중 답으로 바뀜). 자리표시자가 D020·D021을 막을 수 있어 프롬프트에 "사용자가 말한 것만, 말하기 전에는 비워 두고 자리표시자나 추측을 쓰지 않는다"를 더했다(§5.4).
    - **테스트:** 형식 판별 4, 집계형 통과와 사용자 단위와 같은 집계, 집계형 문제 8가지(Q03 설계에 없는 값·두 줄·빈 값, Q04 소수·음수·빈칸·전환 수 초과, Q07 그룹 없음·0명), Q01 실패 뒤 건너뜀, S14(Q02·Q05·Q06 건너뜀, U05, 같은 통계·판단 코드, 정직한 근거 문구), U05 "아니요"는 무효·없으면 미완료, 사용자 단위에 U05 거부, CLI 집계형(U05 질문, 명령에 `--format` 없음, 리포트 문구 3곳)·`--format user`, 화면 업로드(다른 Host 403·JSON 415·읽을 수 없는 파일 422에 사본과 임시 파일 없음, 길이보다 짧게 끊긴 본문 400, 1,000바이트 조각으로 받은 사본이 원본과 같음, 집계형과 U05), 도구의 출처 기록과 숫자 검사, 설계서 섹션(출처 없음 표시, `column`, 분석 미지원 지표 제외, D020·D021, U05 줄). golden 두 개를 다시 만들어 검토했고 예제에 집계형 시나리오 `improvement_totals`를 더했다(통계가 `improvement`와 같지 않으면 생성 스크립트가 멈춘다). 기존 예제 리포트 여섯 개는 바뀌지 않았다.
    - **브라우저 확인 (내장 브라우저, 예제 사본, API 키 없음):** 설계서의 결과 데이터 준비 섹션, 집계형 CSV 검사·U05·분석, 300만 행 51MB CSV를 화면으로 올려 검사까지 약 13초, 분석까지 약 14초(사본 크기 같음, 임시 파일 없음), 휴대폰 폭(375px)에서 가로 넘침 없음.
    - **실제 모델 시험 (`gpt-6-luna`, `tests/test_design_live.py`의 두 시나리오에 출처를 말하는 답을 더함):** 두 번 모두 통과. 프롬프트를 고친 뒤 2회차에는 자리표시자가 없었고, 사용자가 말하기 전 지표의 `data_source`는 비어 있었다.
    - **확인하지 않은 것:** 실제 파일 선택 창으로 고른 큰 파일, 수백 MB 파일의 분석 메모리(§16), macOS·Linux 브라우저.

### 12.9 v0.3 연속형·비율 지표 (기준 문서 1.4, D-56~D-58)

사용자 결정 (2026-11-11): 범위는 Primary까지, 기준값은 과거 데이터에서 계산, 연속형 집계형 입력은 평균·표준편차 열, 비율 지표도 Primary까지. 순서는 연속형·비율 지표를 먼저 하고, 그다음 큰 CSV 메모리 줄이기, 그다음 여러 DB 연결(§16, 기준 문서 변경과 방식 선택이 따로 필요하다).

- [x] **CM-1 통계 함수 (`stats_means.py`):** Welch 검정, 비율 delta method 검정, 로그 척도 상대 신뢰구간, 근사 조건, 표본 크기, 최소 감지 효과, 실현 가능성, 과거 데이터 요약(평균·표준편차·왜도·선형화). 참조값, SciPy·statsmodels 교차 검증, 시뮬레이션(1종 오류율, 포함률, 검정력), 성질 테스트.
  - 진행 메모 (2026-11-11): `stats_means.py`(395줄)와 `tests/test_stats_means.py` 34개. 참조값(적률 손계산, Welch t·자유도·p·신뢰구간, delta method 표준편차 = 공분산 식), SciPy `ttest_ind(equal_var=False)`와 t·p·자유도·신뢰구간 일치, statsmodels `NormalIndPower`와 표본 크기 일치(50:50·30:70·70:30), delta method 분산과 몬테카를로 분산(상대 6% 이내), 시뮬레이션(로그정규 1종 오류율 3.5~6.5%, 분산이 다른 정규의 포함률 93.5~96.5%, 계획 표본의 검정력 77~83%, 비율 포함률), 근사 조건 경계, 검정과 신뢰구간의 일치, 성질. `stats.py`의 `_outcome`·`_worst_case_degradation`·`_require_open_unit`을 공개 이름으로 바꾸고 기간 선택을 `feasibility_horizons`로 꺼냈다(동작 그대로). 시뮬레이션에서 알게 된 것: 로그정규(σ=0.75)는 표본 왜도가 크게 흔들려 1,000명이어도 일부 표본이 근사 조건을 못 채운다. 규칙이 의도대로 보수적으로 동작한 것이다. 예제 `analysis.json`은 새 필드가 `null`로 더해졌을 뿐 숫자는 같다.
- [x] **CM-2 분석:** 모델(`Metric.type`, `denominator_column`, `GroupStats`, `MetricResult.type`), 데이터 검사(숫자 값, 집계형 `_mean`·`_sd`·`_skew`, 비율 집계형 거부), U06, 분석, 리포트 숫자 형식, 해석 payload, 시나리오 S15~S18, 예제.
  - 진행 메모 (2026-11-11): `data.py`(350줄)에서 집계형을 `data_totals.py`(177줄)로 나눴다. `analysis.analyze`는 지표 유형마다 `compare_proportions`·`compare_means`·`compare_ratios`를 부르고, Primary·Guardrail이 검정 불가일 때의 이유 문장을 유형에 맞게 쓴다("전환 수가 너무 적음" 대신 "값의 치우침에 비해 단위가 너무 적음, n 이상 필요"). 리포트·요약 줄·현재까지의 방향 문장은 `metric_value`·`metric_change`로 숫자를 쓴다. 해석 payload는 `denominator_column`도 뺀다(집계 값은 그대로 간다). `tests/test_analysis_numeric.py` 15개: 유형별 비교(Welch·delta method·이항이 한 분석에), S15·S16, 숫자 검사 4가지, 분모 합 0, Q04 문구, 왜도 있는 집계형이 단위별 데이터와 같은 t·p, 왜도 없는 집계형의 U06(모름은 미완료), 집계형 숫자 검사, 비율 집계형 거부, 리포트 숫자 형식. 예제의 이항 리포트는 바뀌지 않았다. 연속형 Primary 시나리오(S17·S18)는 설계 입력이 있어야 해서 CM-3에서 더한다.
- [x] **CM-3 설계:** `DesignInputs`의 `baseline_mean`·`baseline_sd`·`baseline_skewness`, `Source.DATA`, `baseline_data`, 재계산과 검증(D003·D004·D005 확장, D022, D023), `design.md`, `expcopilot baseline`, `sample-size --mean --sd`, 에이전트 도구·프롬프트·표, 실제 모델 시험.
  - 진행 메모 (2026-11-12):
    - **구현:** `design._plan`이 연속형·비율 Primary면 `stats_means.mean_sample_size`를 쓰고, `missing_inputs`·D004가 Primary 유형에 맞는 기준값을 요구한다(`validation.baseline_fields`). D005는 `baseline_mean`·`baseline_sd` > 0과, 감소 목표가 0 이하가 되는 MDE를 막는다. D022(비율 분모 열 없음), D023(과거 데이터의 왜도로 본 근사 조건 > 계획 표본). 새 모듈 `past_data.py`(과거 데이터 검사·계산·기록), `cli_baseline.py`(`expcopilot baseline`), `design_data.py`(결과 데이터 준비 섹션을 `design_report.py`에서 꺼내 연속형·비율 열과 집계형 `_mean`·`_sd`·`_skew` 머리줄, 비율이 있으면 집계형 불가 안내, U06 줄을 더함). `design.md`의 입력 표는 연속형·비율 Primary면 기준 평균·표준편차(·왜도), 계획 표는 "목표값"이고, 재현 정보에 과거 데이터 파일을 적는다. `sample-size`는 `--mean`·`--sd`(그리고 `--table`)를 받는다(`--baseline`과 함께 주면 사용법 오류). 에이전트: `record_inputs`에 `baseline_mean`·`baseline_sd`, `mde_tradeoff`·`feasibility`·표가 Primary 유형을 따르고(평균·표준편차가 없으면 `expcopilot baseline`을 안내하는 오류), 도구 결과의 계획 키는 `target_value`, 프롬프트 ④·⑤에 연속형·비율 지표와 과거 데이터 안내.
    - **테스트:** `tests/test_past_data.py` 15개(연속형 Primary는 평균·표준편차가 없으면 D004 두 개, 연속형·비율·이항 과거 데이터 계산과 기록, 이항은 말한 값을 바꾸고 바꾼 입력을 알림, 문제 5가지, 설계서의 기준값·출처·목표값·열·집계형 머리줄·U06, D023, 명령의 저장·확정 spec 거부·잘못된 데이터, S17 연속형 Primary 출시 검토 후보, S18 치우친 Primary 판단 보류). `tests/test_cli_sample_size.py`에 평균 계산기 3개, `tests/test_agent_tools.py`에 연속형 Primary 3개(말한 평균·표준편차로 6,280명, 기준값 없을 때 표 도구 안내, 기준값 있을 때 표).
    - **실제 모델 시험 (`gpt-6-luna`, `tests/test_design_live.py`에 매출 시나리오를 더함):** 통과. 사용자가 금액을 말하기 전에는 "기간 내 구매 여부"(이항)를 Primary로 잡았다가, 금액을 말하자 연속형으로 바꾸고 말한 평균 5만 원·표준편차 10만 원을 근거와 함께 기록해 6,280명이 나왔다. 관찰: 사용자가 말하기 전 지표의 `data_source`에 "주문 데이터베이스"를 먼저 적었다가 사용자의 말("주문 테이블")로 바꿨다(D-55 프롬프트에도 남는 약점). 지표 이름을 한글과 공백으로 지어 CSV 열 이름이 어색해진다(§3.2는 영문 snake_case, 후속 보완 후보).
- [x] **CM-4 화면과 마무리:** 화면에서 과거 데이터 넣기, README, 예제, 계획서 정리.
  - 진행 메모 (2026-11-12): 초안 실험에 "과거 데이터로 기준값" 보기(`web/analysis.js`, 분석 보기와 같은 구역·카드·업로드 방식). 서버는 `cli_ui_analysis.baseline`(받은 바이트를 숨은 임시 파일에 쓰고 `past_data.summarize`가 통과할 때만 사본을 남기는 `_keep_copy`를 데이터 받기와 같이 쓴다). `cli_ui.py`가 446줄이 되어 화면 문구를 `cli_ui_strings.py`로 옮겼다(384줄). 테스트 3개(초안의 기준값 기록·사본·설계서 반영, 확정 설계 거부, 잘못된 데이터는 아무것도 남기지 않음). 브라우저 확인(내장 브라우저, 연속형 Primary 초안 데모, API 키 없음): 5,000행 과거 데이터에서 평균·표준편차·왜도 계산, 설계서의 기준값·출처·목표값·과거 데이터 파일, 휴대폰 폭에서 가로 넘침 없음. README(영어·한국어)에 `sample-size --mean --sd`, `baseline`, 화면 보기, 지표 유형과 근사 조건을 적고 "v0.1의 한계" 제목을 "한계"로 바꿨다(CHANGELOG 0.1.0 항목의 옛 제목은 그대로 둔다). 예제는 이항 시나리오 그대로다(연속형 예제는 실제로 써 본 뒤 정한다).
- [x] **CM-5 모델 시험 보완 (D-59):** 출처 인용 검사(`update_experiment`, `set_metrics`), 지표 이름 snake_case와 열 이름 형식, D024, 프롬프트·도구 설명, 가짜 LLM 테스트, 실제 모델로 세 시나리오.
  - 진행 메모 (2026-11-12): `agent/tools.py`에 `METRIC_NAME`·`PLAIN_COLUMN`·`_metric_problems`·`_said`(evidence의 `quotes`와 같은 정규화). `assignment_source`는 그 필드만 거부하고 나머지는 반영, `set_metrics`는 목록 전체를 거부하고 지표마다 이유를 모아 돌려준다. `Metric.name`·`column`에 도구 스키마용 설명을 달고, 프롬프트 ④에 이름 규칙을 더했다. D024(손으로 쓴 spec의 이름·열에 공백·기호). 가짜 LLM 대화들은 첫 수에서 출처 없이 지표를 기록하도록 바꿨다(`fakes.unsourced`: 실제 모델도 사용자가 말하기 전에는 출처를 알 수 없다). E2E는 사용자가 출처를 말한 뒤 기록하고, 화면 테스트는 출처가 없어 D021 경고가 더해진다. 새 테스트 13개(출처 인용 통과·지어낸 출처·자리표시자, 배정 출처 거부와 나머지 반영, 이름·열 형식 7가지, D024). 실제 모델 시험(`gpt-6-luna`, 세 시나리오): 모두 통과. 이름은 모두 snake_case(`signup_completed`, `opened_30d`, `revenue_7d` 등)였다. 모델은 여전히 사용자가 말하지 않은 출처를 네 번 보냈는데("주문 데이터" 두 번, "실험 배정 로그", 자리표시자 "실험 배정 기록 위치는 아직 확인되지 않음"), 코드가 모두 거부했고 모델은 사용자의 말("주문 테이블", "실험 배정 테이블")로 다시 기록했다. 최종 설계의 출처는 모두 사용자 원문이다.
- [x] **CM-6 큰 CSV 메모리 (D-60):** 파일에서 직접 읽기와 흘려 읽는 해시, 필요한 열만 읽기, 한 번의 중복 표시로 Q05·Q06, 고유값으로 0/1 검사와 전환 세기, 결과가 같다는 테스트, 전후 측정.
  - 진행 메모 (2026-11-12): `data.load_csv`가 `columns`(필요한 열)와 `shown_path`(화면의 임시 사본이 기록할 경로)를 받고, `data.parse_csv`와 통째 디코딩(`_decode`)을 없앴다. 해시는 `storage.file_sha256`(`hashlib.file_digest`). 필요한 열은 `data.needed_columns`(분석)와 `past_data.needed_columns`(과거 데이터), 화면의 사본은 바이트 대신 파일로 읽는다. 집계형 접미사는 `data.TOTALS_SUFFIXES`로 옮겼다. 테스트 28개 추가: 같은 그룹 중복·교차 배정·빈 그룹을 옛 집합 방식과 25개 무작위 자료에서 비교, 필요한 열만 읽어도 `InputInfo`와 분석 결과가 같음, 빠진 필요한 열은 여전히 Q01, 형식과 행 수는 파일 전체 기준. 측정(tracemalloc 최대치, pandas 3.1, pyarrow 없음): 300만 행 51MB는 읽기 0.60→0.32GB, 검사 0.65GB·12.0초→0.35GB·2.0초, 분석 0.50GB·5.2초→0.40GB·1.2초(합계 약 21초→7초). 쓰지 않는 열 8개가 있는 100만 행 134MB 파일은 최대 1.19GB·11.2초→0.17GB·2.8초. 남은 것: 읽은 뒤 들고 있는 메모리(300만 행에 0.27GB)는 대부분 ID 문자열이다. pyarrow를 쓰면 더 줄지만 새 의존성이라 하지 않았다.

### 12.10 v0.4 DB에서 데이터 가져오기 (기준 문서 1.5, D-61)

- [x] **DB-1 가져오기:** `fetch.py`(SQL 실행, 조금씩 CSV 쓰기, 기록, 연결 정보 가리기, peeking 경고), `cli_fetch.py`(`expcopilot fetch`), `InputInfo.query`와 리포트의 쿼리 기록, SQLite 테스트.
  - 진행 메모 (2026-11-12): `models.QueryRecord`와 `InputInfo.query`(사본 옆 `.fetch.json`을 `data.load_csv`가 읽는다. 없으면 `null`이라 예제 `analysis.json`에 `"query": null`이 더해졌다). 사본 이름 규칙은 `storage.copy_name`으로 옮겨 화면 업로드와 같이 쓴다. `FetchError.setup`은 DB에 닿기 전 문제(URL·SQLAlchemy·SQL 파일)를 표시해 화면이 400과 422를 나눈다. 연결 실패는 쿼리 거부와 다른 문장("Cannot connect with ...")이다. 연결 정보는 `render_as_string(hide_password=True)` 뒤 퍼센트 인코딩을 풀어 보여 준다(Windows 경로의 `C%3A`). SQLAlchemy가 없을 때는 정규식으로 `user:비밀번호@`를 마지막 `@`까지 가린다. 테스트 `tests/test_fetch.py` 22개(함수 15개, SQLite 파일): CSV 내용과 기록, 같은 내용은 같은 이름·바뀐 내용은 새 이름, 가져온 사본의 분석과 리포트의 쿼리 기록, NULL → Q02, 값 글자 6가지, `:이름`·`::date`·`%`가 든 SQL, 쿼리 오류·쓰기 쿼리·빈 SQL은 파일을 남기지 않음, SQL 파일 없음·알 수 없는 방언·열 수 없는 DB·URL 없음·SQLAlchemy 없음, 비밀번호 가리기(드라이버 오류, 오류 속 URL, SQLAlchemy가 못 읽는 URL), 기본 SQL, peeking 경고, 명령(확정·영어, 초안·한국어, URL 없음).
- [x] **DB-2 화면:** 실험 보기에 SQL 파일 미리 보기와 "DB에서 가져오기"(분석·기준값 보기), 브라우저 확인.
  - 진행 메모 (2026-11-12): `cli_ui_analysis.query_view`·`fetched`, `receive`·`baseline`의 답 만들기를 `_checked`·`_recorded`로 꺼내 같이 쓴다. `cli_ui.LocalServer.fetch`와 대화 진행 중 거부를 `_no_conversation`으로 묶었다(`cli_ui.py` 399줄). `web/analysis.js`의 `dbCard`(쿼리 펼쳐 보기, 연결 정보, 설정 안내, 버튼)를 결과 분석과 기준값 보기에 둔다. 화면 문구 7개와 한국어. 테스트 `tests/test_fetch_screen.py` 5개: 확정 설계의 가져오기 → 검사·질문·peeking 경고 → 분석 리포트의 쿼리 기록, 빠진 설정의 400과 쿼리 오류의 422, 화면에 비밀번호 없음, SQLAlchemy 없이도 가리기, 초안의 과거 데이터로 기준값 기록. 브라우저 확인(SQLite 29,600행 결과, 3,000행 과거 데이터): 두 보기 모두 가져오기·검사·기록까지 동작했다.
- [x] **DB-3 마무리:** README(설치 `[db]`, 드라이버, 읽기 전용 계정), 결과 데이터 준비 섹션에 SQL 파일 위치 안내, 계획서 정리.
  - 진행 메모 (2026-11-12): README 두 언어에 "5. DB에서 데이터 가져오기"(쿼리 위치, URL 설정, `uv run --with <드라이버>`, DB별 드라이버·URL 표, 읽기 전용 계정, 사본과 기록, NULL, peeking, `pip install ".[db]"`), 화면 항목, 설정 표, 한계의 실험 기간 문장. `design.md`의 결과 CSV 아래에 `queries/results.sql` 안내 한 문장(golden 두 개와 예제 `design.md` 갱신). 실제 원격 DB(PostgreSQL, Databricks 등)에는 연결해 보지 않았다(드라이버별 차이는 SQLAlchemy 방언에 맡김).
- [x] **DB-4 이른 결과 보류 (D-62):** 가져온 시각과 확정 시각 + 권장 기간을 비교하는 V03, `HOLD` 근거와 다음 행동, `fetch` 경고 문구, 설계서의 V03 줄, 시나리오 S19.
  - 진행 메모 (2026-11-12): `checks.duration_days`(U01과 같이 쓴다)·`too_early`·`fetched_check`, `analysis.analyze`가 `InputInfo.query`가 있을 때만 V03을 더하고 `_hold`에 근거와 다음 행동(`NEXT_ACTIONS["early"]`)을 넣는다. `fetch.early_warning`은 `too_early`를 써서 권장 기간이 없으면 U01처럼 최소 7일로 보고, 분석이 V03으로 보류된다고 알린다. 설계서의 "데이터로 확인하는 항목"에 V03 줄(golden 두 개와 예제 `design.md` 갱신, 예제 리포트는 직접 올린 CSV라 그대로). 한국어 6문장. 테스트 8개 추가: S19 7개(권장 기간 정각·1초 이름·확정 전, 근거·다음 행동·시각 문장·현재까지의 방향, 직접 올린 CSV에는 V03 없음, 품질 FAIL이어도 V03 검사, 확정 시각 없음 `skipped`), 권장 기간 없는 경고 1개. 가져온 사본 분석 테스트는 권장 기간 정각에 가져오게 바꾸고 V03 통과를 확인한다. 화면 테스트는 확정 2일 뒤 가져온 사본이 "예" 답에도 `HOLD`인지 확인한다. README 두 언어의 peeking 항목과 한계 문장.

## 13. 기술적 위험과 대응

| ID | 위험 | 가능성 | 영향 | 대응 | 조기 신호 |
|---|---|---|---|---|---|
| R1 | LLM이 숫자를 지어내거나 단위를 잘못 바꿈 | 높음 | 높음 | evidence 검증(§5.3), 인자 없는 계산 도구, 출처 표시, 사용자 확정 단계, 해석의 숫자 금지 검사(§5.6) | 스크립트 테스트에서 거부 누락 |
| R2 | Agent 루프 불안정 (도구 반복 호출, 질문 누락, 흐름 이탈) | 중간 | 높음 | 도구 5개 제한, 반복 한도, spec을 상태로 사용, 자동 재계산, 스크립트 테스트, 위저드 폴백(§12.5) | W2-6에서 시나리오 완주율 저조 |
| R3 | 통계 구현 오류 | 중간 | 매우 높음 | 참조값·교차 검증·시뮬레이션·성질 테스트(§9), 공식 문서화, 리포트에 방법 명시 | 허용 오차 초과 |
| R4 | LLM 해석이 과장되거나 판단과 모순 | 중간 | 높음 | 판단은 코드가 결정(§6.7), `decision_echo`·`validity_echo` 검사, 판단·수치 섹션은 템플릿, "AI 해석 (검토 필요)" 표시 | 해석 폐기 비율 증가 |
| R5 | OpenAI 의존 (비용, 키, 호환성). OpenAI가 tool calling을 Responses API로 옮기는 중이라 Chat Completions에서 쓸 수 있는 모델이 줄어들 수 있다(D-34) | 높음 | 중간 | LLM 없는 경로, `OPENAI_BASE_URL`, `EXPCOPILOT_MODEL`, Fake 테스트, 지원 범위 명시, 모델 거부 시 안내 메시지. 기본 모델이 tool calling을 못 하게 되면 Responses API 전환을 결정한다 | `pytest -m llm` 실패, 이슈에서 키·모델 관련 문의 |
| R6 | CSV 다양성 (인코딩, 컬럼명, 이벤트 단위 데이터) | 높음 | 중간 | 명시적 스키마, 매핑 옵션, 원인과 수정 방법을 알려 주는 오류, 예제 파일 | 실제 데이터로 시험 시 실패 |
| R7 | 범위 확장 압력 (매출 지표, A/B/n 등) | 중간 | 중간 | Out of Scope 명시, `unsupported` 지표는 기록만, 새 요구는 §16에 적고 v0.1에 넣지 않음 | 작업 중 "이것도 하면 좋겠다" |
| R8 | 일정 (1인, 투입 시간 불확실, 3주 차 버퍼 없음) | 중간 | 높음 | 기능마다 결정론적 부분 우선, M1 마일스톤, 체크포인트, Should를 버퍼로 사용, W1 버퍼로 W3-1 선행 | 주차 완료 조건 미달 |
| R9 | 사용자의 통계 오해 (peeking, "유의하지 않음 = 효과 없음", "Guardrail 비유의 = 안전") | 높음 | 중간 | 판단 3층 분리, 표본 미달 시 `HOLD`, Guardrail 최대 악화 폭 표시, 신뢰구간과 MDE 비교 문구, 표현 규칙(§10.4) | 사용 테스트 피드백 |
| R10 | Windows 호환 (경로, 인코딩, 콘솔) | 중간 | 중간 | `pathlib`, 명시적 인코딩, 1주 차부터 Windows CI | CI 실패 |
| R11 | 개인정보 노출 | 낮음 | 높음 | LLM에 집계값만 전송, payload 검사 테스트, 교차 배정 예시 ID는 터미널에만 표시 | — |
| R12 | 사용자 확인 질문에 확인 없이 "예"로 답함 | 중간 | 중간 | 답을 "사용자 진술"로만 기록하고 검증으로 표시하지 않음(§10.4), 질문을 구체적으로 작성, `design.md`에 미리 공개해 실험 전에 준비하게 함 | — |
| R13 | 판단이 보수적이라 `HOLD`가 잦아 쓸모없게 느껴짐 | 중간 | 중간 | `HOLD` 이유와 해결 방법을 항목별로 안내(§6.7.5), 분석 조건을 `design.md`에 미리 공개, 통계 결과는 참고용으로 계속 제공 | 사용 테스트 피드백 |

---

## 14. 완료 조건

### 14.1 모든 작업 공통

- [ ] 해당 기능의 테스트를 추가했고 `uv run pytest`가 통과한다
- [ ] `uv run ruff check`, `uv run ruff format --check`가 통과한다
- [ ] 새 임계값·기본값은 `config.py`와 이 문서 §6.8에 함께 반영했다
- [ ] 사용자에게 보이는 출력이 바뀌었다면 golden 파일 변경을 검토했다
- [ ] 결정이 바뀌었다면 §0을 갱신했다
- [ ] 구현이 계획과 달라진 부분을 이 문서에 반영했다
- [ ] 해당 주차 체크박스(§12)를 갱신했다

### 14.2 v0.1.0 릴리스

- [ ] §12의 모든 주차 완료 조건(M1 포함)을 만족한다
- [ ] PROJECT_OVERVIEW.md §9의 성공 기준을 만족한다. 자동 기준은 테스트로, 수동 기준은 이 체크리스트로 확인한다
- [x] CI가 Ubuntu·Windows에서 통과한다 (커밋 `4b0ff39`, CI #20)
- [x] (수동) 새 환경 1곳 이상에서 README 빠른 시작을 재현했다 (목표 5분, 걸린 시간 기록) — 2026-11-07, Windows의 새 clone에서 2분 23초
- [x] (수동) 실제 LLM으로 회원가입 시나리오를 설계부터 분석까지 1회 완주하고 결과를 보관했다 — 2026-11-07, 사용자가 장바구니 무료배송 배너 시나리오로 완주했고 사용자 결정으로 이것으로 인정했다(회원가입은 설계까지). 설계 대화(`gpt-6-luna`)와 분석(연습용 합성 CSV, AI 해석 통과)의 결과가 로컬 `experiments/20261107-cart-free-shipping-banner/`에 있다
- [x] 예제 데이터와 예제 산출물이 저장소에 있다 (W4-3, `examples/`)
- [x] README에 v0.1의 통계 가정과 한계(§0.1, PROJECT_OVERVIEW.md §8.3)를 적었다 (W4-4)
- [x] LICENSE, CHANGELOG가 있고 버전이 `0.1.0`이다 (W4-4, W4-5)

---

## 15. 의존성

W1-1에서 `uv.lock`으로 고정한다. 최소 버전은 `pyproject.toml`에 적는다.

| 구분 | 패키지 | 용도 |
|---|---|---|
| 런타임 | `typer` | CLI (0.27부터 click에 의존하지 않는다) |
| 런타임 | `rich` | 표 출력 (Typer와 함께 설치되지만 직접 쓰므로 명시) |
| 런타임 | `pydantic` (v2) | 데이터 모델, 도구 스키마 |
| 런타임 | `openai` | LLM 호출 (3.x, HTTP 라이브러리 `httpx2`를 함께 설치한다) |
| 런타임 | `numpy`, `scipy` | 통계 계산 (`numpy`는 W3-1 시뮬레이션 테스트에서 처음 직접 써서 그때 `pyproject.toml`에 명시했다) |
| 런타임 | `pandas` | CSV 로딩·집계 (W3-3에서 `pyproject.toml`에 명시. 분석할 때만 불러온다) |
| 개발 | `pytest` | 테스트 |
| 개발 | `ruff` | lint, format |
| 선택 (`[db]`) | `sqlalchemy` (2.x) | DB에서 데이터 가져오기(D-61). `uv tool install 'experiment-copilot[db]'`로 설치하고, DB별 드라이버(`psycopg`, `pymysql`, `snowflake-sqlalchemy`, `sqlalchemy-bigquery`, `databricks-sqlalchemy` 등)는 사용자가 설치한다. 가져올 때만 불러온다 |
| 개발 | `statsmodels` | 교차 검증 |
| 개발 | `sqlalchemy` | `fetch` 테스트(표준 라이브러리 SQLite로, 네트워크 없음) |

추가하지 않는 것: 템플릿 엔진(Jinja 등), `python-dotenv`, LangChain·LangGraph, 웹 프레임워크, ORM 모델(SQLAlchemy는 SQL 실행에만 쓴다), DB 드라이버(사용자가 설치), 속성 기반 테스트 라이브러리. 로컬 화면(D-51)은 표준 라이브러리(`http.server`, `threading`, `queue`, `webbrowser`)와 직접 쓴 HTML·JS만 쓴다(외부 스크립트·CDN 없음). 새 의존성이 필요하면 이 표와 §0을 먼저 고친다.

---

## 16. 후속 버전 후보

v0.1 범위가 아니다. 작업 중 떠오른 요구는 여기에 적고 v0.1에 넣지 않는다.

- ~~연속형 지표 (Welch t-검정), 비율 지표 (delta method)~~: 2026-11-11 기준 문서 1.4로 v0.3 범위에 넣었다(§12.9, D-56).
- A/B/n 테스트와 다중 비교 보정
- 단측·비열등성 검정 (Guardrail용)
- 순차 검정, CUPED, Bayesian A/B 테스트
- 세그먼트 분석, 이질적 효과 분석
- 세션·클러스터 단위 배정
- OpenAI 외 LLM 공식 지원
- 차트, HTML 리포트, 한국어 리포트 템플릿
- 분석 실행 이력과 peeking 경고 강화
- PyPI 배포, `init` 명령
- 사전 설계 없는 사후 분석 (D-25)
- 원인이 확인된 교차 배정 사용자 제외 옵션 (D-20)
- CSV 타임스탬프 기반 실험 기간·일별 유입 검증 (U01을 데이터 확인으로 전환)
- 소표본 정확 검정 (D-27)
- ~~데이터 소스 직접 연결~~: 2026-11-12 기준 문서 1.5로 v0.4 범위에 넣었다(§12.10, D-61, SQLAlchemy 연결 URL). 처음 기록: 내 컴퓨터에 둔 접속 정보로 웨어하우스·DB(BigQuery, Snowflake, PostgreSQL 등)에 추출 쿼리를 실행하고, 결과를 `data/`에 사본으로 남기며, 실행한 쿼리와 사본의 SHA-256을 리포트에 기록한다. 2026-11-11 사용자가 "자동으로 데이터를 수집하는 방법"을 물어 기록했다. 기준 문서 §8.3의 "외부 데이터 웨어하우스 연동"이 범위 밖이므로 기준 문서 변경 절차(§0.2)가 필요하다. 데이터 소스마다 드라이버 의존성이 늘고, 지표 정의를 쿼리로 옮기는 부분이 회사마다 다르다. 실험 중에 반복해서 가져오지 않고 종료 기준을 채운 뒤 한 번 가져와야 한다(peeking). 사용자가 쓰는 데이터 소스를 알고 나서 정한다. 그 전까지는 집계형 CSV(D-53)와 설계서의 결과 데이터 준비(D-55)로 대신한다. **2026-11-11:** 웨어하우스 하나의 REST API로 결과를 가져오는 기준 문서 변경안(v0.3)을 제안했으나, 사용자가 지금은 하지 않기로 했다(2026-11-11). 오픈소스로는 웨어하우스 하나가 아니라 여러 DB를 연결할 수 있어야 한다는 방향이다. 다시 다룰 때 비교할 방식: (a) 데이터 소스의 CLI가 내보낸 CSV를 받는 명령 실행(`bq query --format=csv`, `psql --csv`, Databricks CLI 등. 드라이버 의존성이 없고 실행한 명령을 리포트에 기록), (b) SQLAlchemy 연결 URL 하나로 여러 DB(소스별 드라이버는 사용자가 골라 설치하는 선택 의존성), (c) 소스별 어댑터(REST API 등, 소스가 둘 이상일 때만 공통 인터페이스, CLAUDE.md 규칙 13). 어느 방식이든 SQL은 사람이 쓰고 LLM은 SQL·테이블 구조·원시 데이터를 보지 않으며, 가져온 결과는 지금의 CSV 사본과 같은 흐름(품질 검사 → 질문 → 판단)을 탄다.
- ~~큰 CSV의 메모리 줄이기~~: 2026-11-12 사용자 요청으로 진행했다(§12.9 CM-6, D-60). 처음 기록: 지금 분석은 파일 크기의 약 13배 메모리를 쓴다(2026-11-11 측정: 100만 행 17MB에 0.22GB·약 7초, 300만 행 51MB에 0.65GB·약 24초).
- ~~로컬 화면(UI)~~: 2026-11-10 기준 문서 1.3으로 v0.2 범위에 넣었다(§12.7, D-51). 아래는 처음 기록한 내용이다. 브라우저에서 설계 대화, 확인 질문 답변, 분석 실행, 리포트 보기를 하는 로컬 웹 화면. 2026-11-07 사용자 요청으로 기록했다. 터미널 대신 화면에서 진행하고 결과를 보고 싶다는 요구다. 기준 문서 §8.3의 "웹 프론트엔드"는 v0.1 범위 밖이므로, 넣으려면 기준 문서 변경 절차(§0.2)가 필요하다. 그 전까지는 `report.md`를 VS Code의 Markdown 미리보기 등으로 렌더링해 본다.

---

## 17. 변경 이력

결정·범위·일정·구조가 바뀐 경우만 적는다. 사소한 수정은 git 기록으로 충분하다.

| 날짜 | 변경 |
|---|---|
| 2026-10-24 | 초안 작성 (D-01~D-18) |
| 2026-10-24 | 문서 운영 규칙 추가, 문서 역할 분리(D-19), §12.5를 기준 문서의 핵심·확장 범위와 연결, §17 신설 |
| 2026-10-24 | 사용자 리뷰 반영: 교차 배정 FAIL(D-20), 표본 미달 시 `HOLD`(D-21), 판단 3층 구조(D-22, §6.7 재작성), 종료 조건 검증 가능성 3분류(D-23), 로드맵 재조정과 M1(D-24, §11·§12), 사전 설계 없는 분석 제외(D-25), 해석 숫자 금지(D-26), Fisher 참고값 제거(D-27), 판단 구조 테스트(§9.5), 표현 규칙(§10.4), Must/Should/Could 재분류 |
| 2026-10-24 | 프로젝트 이름 확정(D-28), O-4를 CLI 명령 이름으로 좁힘 |
| 2026-10-24 | 라이선스 MIT 확정(D-29), O-3 해소 |
| 2026-10-24 | 저작권자 표기(D-29), CLI 이름 `expcopilot`(D-30), Python 3.11(D-31) 확정, O-4·O-5 해소 |
| 2026-10-24 | W1-1 완료(CI 미실행), 작업 완료 표시 규칙(✅와 진행 메모) 추가, ruff의 `docs/` 제외를 §9.4에 기록 |
| 2026-10-24 | 첫 CI 실패 원인(GitHub Actions의 강제 색상 출력)과 조치를 W1 진행 메모에 기록, §9.3에 CLI 출력 테스트 원칙 추가, CI 액션을 Node 24 버전으로 갱신 |
| 2026-10-24 | CI 통과 기록(W1), W1-2 완료, §3.1에 모델 규칙(타입만 검사, 알 수 없는 필드 거부, 시간대 필수) 추가, §9.1에 문서 일치 테스트 추가 |
| 2026-10-24 | W1-3 완료. MDE 방향(D-32)과 statsmodels 교차 검증 범위(D-33) 결정, §6.2·§6.3·§4.2·§9.2·§3.2 갱신 |
| 2026-10-24 | W1-3 CI 통과 기록, W1-4 완료, §6.4에 시그니처·동작, §3.2에 `MdeOption` 추가 |
| 2026-10-24 | W1-4 CI 통과 기록, W1-5 완료로 1주 차 마무리, §4.2에 `sample-size` 동작 규칙, §10.3에 형식 함수, §15에 `rich` 추가 |
| 2026-10-24 | W1-5 CI 통과 기록, W2-1 완료, §4.2에 `validate` 동작, §7에 recompute·검증 원칙, §3.5에 저장 형식, §2.2에 `primary_metric` 추가 |
| 2026-10-24 | W2-1 CI 통과 기록, W2-2 완료(M1 조건 2개 충족), §10.1 렌더링 규칙, §6.7.2 문구 정본 위치, §9.1 golden 갱신 절차, §4.2 design.md 저장 |
| 2026-10-24 | W2-2 CI 통과 기록, W2-3 완료. 기본 모델·tool calling 방식(D-34) 결정, §6.8에 모델 상수, §4.3·§5.5·§13 R5·§15 갱신, §2.3의 `stats.py` 규칙을 실제(`models`·`config`)에 맞게 수정, §9.1에 클라이언트·구조 테스트 추가 |
| 2026-10-24 | W2-3 CI 통과 기록, W2-4 완료. §5.2에 도구 구현 세부, §5.3에 evidence 검증 구현 세부, §2.2에 `out_of_range`, §9.1에 도구 테스트 추가 |
| 2026-11-05 | W2-4 CI 통과 기록, W2-5 완료(M1 조건 2개 충족). §5.1에 루프 구현 세부, §4.2에 `design` 동작, §3.5에 `--name` 오류 처리와 폴더 이름 고정, §5.2 `execute` 반환값, §5.5 키 없음 안내 시점, §9.1 테스트 파일 |
| 2026-11-05 | `design`의 `--name` 옵션 제거(D-35). §3.5·§4.2·§5.1 갱신 |
| 2026-11-05 | W2-6 완료. 실제 모델 시험 결과로 §5.1 루프(도구 호출과 함께 온 글), §5.4 프롬프트 원칙, D-34 재검토(luna 유지, sol 선택 안내), D-36과 §6.8 요청 제한 상수, §4.3·§5.5, §9.1 실제 LLM 테스트, README 초안 |
| 2026-11-06 | M1 체크박스 2개 갱신(GitHub clone 재확인, 사용자 직접 대화). 대화 자동 기록(D-37): §3.5 폴더 구성, §4.2 `design`, §5.1 |
| 2026-11-06 | W2-5·W2-6 CI 통과 기록(#14까지), M1 달성 |
| 2026-11-06 | W3-1 완료. §6.5·§6.6에 구현 세부와 시그니처, §3.3에 W3-1에서 만든 모델, §9.2에 W3-1 교차 검증 함수, §15에 `numpy` 명시 |
| 2026-11-06 | W3-2~W3-6 완료. §2(`analysis_report.py` 분리, 다음 행동 문구 위치), §3.3 모델 차이, §6.5 상대 개선 신뢰구간, §6.7·§8.3·§10.2 구현 세부, §6.8 `EXAMPLE_VALUES_SHOWN`, §9.2 W3-2 교차 검증, §15 `pandas` |
| 2026-11-07 | W3-7 완료. §5.6 구현 세부, §9.1 해석·개인정보·실제 LLM 테스트 파일 |
| 2026-11-07 | W3-1~W3-7 CI 통과 기록, W3-8 완료로 3주 차 마무리. §2(CLI 분리), §4.2 `analyze` 구현 세부와 `--format` 보류, §4.3 키 없음 안내, §9.1 분석 경로 E2E |
| 2026-11-07 | W4-1~W4-4 완료, W4-5 일부(버전 0.1.0, 새 환경 재현). §4.4 종료 코드 130과 안정화 규칙, §9.1 전체 경로·실패 경로·예제 테스트, §14.2 체크박스 4개 |
| 2026-11-07 | 예제 경로 CI 실패 수정, CI #20 통과 기록, 저장소 공개 보류(사용자 결정) |
| 2026-11-07 | §16에 로컬 화면(UI) 후속 후보 추가(사용자 요청) |
| 2026-11-07 | §14.2 실제 LLM 완주 항목을 장바구니 시나리오로 인정(사용자 결정) |
| 2026-11-07 | `v0.1.0` 태그(커밋 `6ba7541`). §12.6에 v0.1.0 이후 보완 후보(사용자 피드백) 추가 |
| 2026-11-12 | 권장 기간 전에 가져온 결과는 판단 보류(사용자 결정). D-62, §2 `checks.py`, §3.3 `Check.code`, §4.2 `fetch`, §6.7.2 V03, §6.7.3 불변 조건과 현재까지의 방향, §6.7.5, §9.5 S19, §10.1, §10.2, §12.10 DB-4 |
| 2026-11-12 | DB-1~DB-3 완료(D-61 구현). §2 `fetch.py`·`cli_fetch.py`, §4.2 `fetch`, §4.5 실험 보기 `query`와 `fetch` 응답, §10.2 재현 정보, §12.10 진행 메모 |
| 2026-11-12 | 기준 문서 1.5(DB에서 데이터 가져오기, 소유자 승인). D-61, §4.1 `fetch`, §4.3 `EXPCOPILOT_DB_URL`, §4.5 화면 API, §6.8 `FETCH_CHUNK_ROWS`, §12.10 신설, §15 `sqlalchemy`(선택·개발), §16 |
| 2026-11-12 | 큰 CSV 메모리 D-60. §8.2 큰 파일, §12.9 CM-6, §16 |
| 2026-11-12 | 모델 시험 보완 D-59(출처 인용, 지표·열 이름 형식). §5.2 도구 검사, §7 D024, §12.9 CM-5 |
| 2026-11-11 | 기준 문서 1.4(연속형·비율 지표, 소유자 승인). D-56~D-58, §6.2.1·§6.4.2·§6.5.1~§6.5.3, §6.7.2 U06, §6.8 상수 2개, §7 D003·D004 확장·D022·D023, §8.4 과거 데이터, §12.9 신설, §16. 모델·명령·모듈 세부는 각 단계에서 구현과 함께 쓴다 |
| 2026-11-11 | 데이터 준비와 큰 파일(사용자 결정): 집계형 CSV D-53, 화면 업로드 원본 전송 D-54, 결과 데이터 준비와 데이터 출처 D-55. §2 `design_report.py`, §3.2·§3.3 모델, §4.2 `--format`, §4.5, §5.2·§5.4, §6.7.2 U05, §6.8 `UPLOAD_CHUNK_BYTES`, §7 D020·D021, §8, §9.5 S14, §10.1, §12.8 신설, §16 데이터 소스 직접 연결·큰 CSV 메모리 |
| 2026-11-11 | UI-2 분석 화면(D-52, 사용자 결정). §2 `cli_ui_design.py`·`cli_ui_analysis.py`, §4.1·§4.5 분석 API와 화면, §9.1, §12.7 진행 메모, P4 제목을 완료로 |
| 2026-11-10 | 400줄을 넘은 모듈 나누기(동작 변화 없음): `checks.py`, `report_results.py`, `validation.py`, `agent/tool_types.py`, `agent/compute_tools.py`. §2.1 구조, §2.2 모듈 책임과 Core import 방향(표 중간에 끼어 표를 끊던 다음 행동 문단은 표 뒤로), §2.3 Core 목록, §5.2·§5.3·§6.7·§7·§8.3·§10.2의 모듈 경로(§5.3의 P4 뒤 낡은 `tools.` 경로 포함), §12.6 진행 메모 |
| 2026-11-10 | 기준 문서 1.3(로컬 화면, 소유자 승인). D-51, §2 `cli_ui.py`·`markdown_html.py`·`web/`, §4.1·§4.5 `ui`, §6.8 `UI_PORT`·`UI_POLL_SECONDS`, §9.1, §12.7, §15, §16 |
| 2026-11-09 | 가정 비율 비교 D-50. §3.3 `AssumedBaseline`, §10.2 통계 결과 |
| 2026-11-09 | P4 실제 모델 시험 1 반영: D-49(가정한 기준 비율), D-45·D-47 보완, §3.2 `Source.ASSUMED`, §5.1 요약, §5.2 `pause_design` 인자·`assumed`, §5.4, §7 D019, §10.1 |
| 2026-11-09 | P4 차별점 강화 결정 D-43~D-48. §2 모듈 책임, §4.2 `design`, §5.1~§5.5 도구 7개·표 표시·문자 검사·멈춤, §6.3 하루 평균, §6.4.1 최소 감지 효과, §6.8 상수 5개, §7 D007·D018, §9.1, §10.1, §12.6 |
| 2026-11-08 | 확정 화면 기록 완료. D-37, §5.1 대화 기록, §6.8 `TRANSCRIPT_WIDTH`, §12.6 |
| 2026-11-07 | P3 현재까지의 방향 완료. D-42, §2 `interim.py`, §3.3 `Provisional`, §5.6 payload 제외, §6.7.2 U02 문구, §6.7.3 규칙 표, §10.2 리포트 구성, §10.4 표현 |
| 2026-11-07 | P2 한국어 출력 완료. D-41(O-2 변경), §2 `text.py`·`text_ko.py`·`cli_sample_size.py`, §4.2 한국어 답, §4.3 `EXPCOPILOT_LANG`, §6.8 `DEFAULT_LANGUAGE`, §9.1 출력 언어 테스트, §10 한국어 서식 |
| 2026-11-07 | P1 탐색형 설계 대화 완료. 기준 문서 1.2(배정 단위) 반영, D-38~D-40, §3.2 모델, §5.3 자유 텍스트 숫자 검사, §5.4 단계별 인터뷰, §6.3 종료 기준, §7 D016·D017, §10.1 설계서 구성 |
