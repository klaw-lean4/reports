# klaw-lean4 보고서 2026-12-13

대한민국 법령을 컴파일러와 Lean 4로 검사하는 [klaw-lean4](https://github.com/klaw-lean4/klaw-lean4)의 현황입니다. 스크립트가 빌드 출력과 GitHub 기록에서 만들었고, LLM은 쓰지 않았습니다. 기간은 2026-12-07부터 2026-12-13까지 7일입니다.

빌드 지표는 2026-12-12에 끝난 전체 빌드(커밋 [`ea1fdf0`](https://github.com/klaw-lean4/klaw-lean4/commit/ea1fdf0186120d818e790497e72626d778b915b7), 법령 스냅샷 2026-12-09)의 값입니다.[^m]

## 1. 한 쪽 요약

| 지표 | 값 | 증감 · 비교한 때 | 출처 |
|---|---:|---|---|
| 유효 인용률 | 97.07% | 첫 보고 | [^m] |
| IR 파싱률 | 96.97% | 첫 보고 | [^m] |
| 원문 대조가 끝난 발견 | 10 | +10 · 기간 시작(2026-12-07) | [^f] |
| 공리 감사를 통과한 Lean 선언 | 1,697,751 | 첫 보고 | [^m] |
| 열린 버그 이슈 | 6 | +6 · 기간 시작(2026-12-07) | [^g] |

유효 인용률은 인용한 조·항·호가 실제로 있는 비율이고, IR 파싱률은 문장을 규범 형식으로 읽은 비율입니다. 공리 감사 선언 수는 빌드 실행마다 센 수의 합이라 고유한 선언의 수보다 큽니다.

## 2. 빌드별 지표

![빌드별 유효 인용률 (%)](charts/2026-12-13/refs.svg)

![빌드별 IR 파싱률 (%)](charts/2026-12-13/parse.svg)

![빌드별 공리 감사를 통과한 Lean 선언 수](charts/2026-12-13/audit.svg)

| 빌드 | 커밋 | 코퍼스 | 법령 수 | 유효 인용률 | 원문 왕복률 | IR 파싱률 | A | B | C | M | 충돌 후보 | 해소 쌍 | 공리 감사 선언 |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 2026-12-12 | [`ea1fdf0`](https://github.com/klaw-lean4/klaw-lean4/commit/ea1fdf0186120d818e790497e72626d778b915b7) | 법령·행정규칙 | 29,512 | 97.65% | 100.00% | 96.78% | 16,854 | 0 | 65 | 1,775 | 65 | 2,071 | 350,952 |
| 2026-12-12 | [`ea1fdf0`](https://github.com/klaw-lean4/klaw-lean4/commit/ea1fdf0186120d818e790497e72626d778b915b7) | 자치법규 | 167,988 | 96.68% | 100.00% | 97.03% | 145,307 | 0 | 190 | 1,771 | 179 | 2,088 | 1,346,799 |

| 빌드 | 커밋 | 빌드 시간 | 최고 메모리 |
|---|---|---:|---:|
| 2026-12-12 | [`ea1fdf0`](https://github.com/klaw-lean4/klaw-lean4/commit/ea1fdf0186120d818e790497e72626d778b915b7) | 모름 | 모름 |

등급: A 구조 결함(커널 확인), B 모든 상황에서 충돌, C 증인이 있거나 읽기에 따라 충돌, M 기계적 신호. A와 M은 후보를 센 수이고 링커·파서의 오탐이 들어 있습니다(5절). 원문과 대조한 것은 4절에만 싣습니다.[^m]

## 3. 분야별 현황

### 법령 위계별 파싱

| 코퍼스 | 위계 | 문장 단위 | IR 파싱률 |
|---|---|---:|---:|
| 법령·행정규칙 | 헌법 | 400 | 97.00% |
| 법령·행정규칙 | 법률 | 456,371 | 97.51% |
| 법령·행정규칙 | 대통령령 | 406,091 | 98.80% |
| 법령·행정규칙 | 총리령·부령 | 299,784 | 98.93% |
| 법령·행정규칙 | 행정규칙 | 1,498,801 | 95.60% |
| 법령·행정규칙 | 규칙 | 20,144 | 95.93% |
| 자치법규 | 조례 | 6,785,273 | 97.13% |
| 자치법규 | 규칙 | 1,728,588 | 96.66% |

### 구조 검사별 신호 수

| 등급 | 검사 | 법령·행정규칙 | 자치법규 |
|---|---|---:|---:|
| A | 없는 별표·서식 인용 | 1,380 | 119,446 |
| A | 없는 조 인용 | 4,765 | 6,681 |
| A | 없는 항 인용 | 3,775 | 6,570 |
| A | 없는 호 인용 | 2,736 | 6,246 |
| A | 없는 목 인용 | 2,169 | 2,428 |
| A | 삭제된 조 인용 | 1,192 | 3,016 |
| A | 같은 조 번호가 둘 | 344 | 571 |
| A | 삭제된 항 인용 | 260 | 349 |
| A | 부칙의 없는 조 인용 | 233 | 0 |
| M | 위임 미이행 후보 | 1,621 | 0 |
| M | 없는 별표·서식 인용 | 2 | 1,069 |
| M | 삭제된 조 인용 | 21 | 393 |
| M | 없는 호 인용 | 28 | 74 |
| M | 없는 항 인용 | 30 | 61 |
| M | 없는 조 인용 | 20 | 46 |
| M | 없는 목 인용 | 13 | 32 |
| M | 삭제된 항 인용 | 9 | 30 |
| M | 같은 조 번호가 둘 | 0 | 5 |
| M | 준용 순환 | 1 | 1 |
| M | 위헌 결정 뒤 개정됨 | 2 | 0 |
| M | 위헌 결정 조문이 남음 | 1 | 0 |

### 원문 유형별 입력

| 유형 | 목록의 항목 | 읽은 본문 XML | 본문 XML |
|---|---:|---:|---:|
| 행정규칙 | 24,367 | 24,367 | 24,367 |
| 행정심판례 | 35,352 | 35,352 | 35,352 |
| 헌재결정례 | 38,760 | 38,760 | 38,760 |
| 법령해석례 | 8,979 | 8,979 | 8,979 |
| 법령 | 5,640 | 5,640 | 5,640 |
| 별표·서식 목록 | 40,085 | 0 | 0 |
| 자치법규 | 162,349 | 162,348 | 162,348 |
| 판례 | 175,765 | 125,115 | 125,115 |
| 조약 | 3,618 | 3,618 | 3,618 |

신호 수는 대조하지 않은 후보입니다.[^b]

## 4. 원문과 대조가 끝난 발견

### A · 없는 목 인용 · 과학기술기본법 시행규칙

시행규칙 제9조가 시행령 제49조제3호 라목을 인용하는데, 시행령 제49조제3호에는 목이 없다.

> **과학기술기본법 시행규칙 제9조 제1항**: 영 제49조제3호 라목의 규정에 따라 육성대상으로 지정하는 법인 또는 단체는
>
> **과학기술기본법 시행령 제49조 제3호**: 3. 「기초연구진흥 및 기술개발지원에 관한 법률」 제9조에 따라 설립된 한국과학기술한림원

대조 2026-12-12, Claude (klaw agent), scripts/ir_findings.py verify, 스냅샷 2026-12-09 · [#145](https://github.com/klaw-lean4/klaw-lean4/issues/145)[^f]

### A · 없는 항 인용 · 주류제조관리사에 관한 규칙

규칙 제5조가 「주세법」 제19조제6항을 인용하는데, 「주세법」 제19조는 제5항까지 있다.

> **주류제조관리사에 관한 규칙 제5조**: 제19조제6항 단서에 따라 학과시험을 면제받으려는 사람은
>
> **주세법 제19조**: ⑤ 이미 납부하였거나 납부하여야 할 가산세는

대조 2026-12-12, Claude (klaw agent), scripts/ir_findings.py verify, 스냅샷 2026-12-09 · [#145](https://github.com/klaw-lean4/klaw-lean4/issues/145)[^f]

### A · 없는 항 인용 · 국제상표등록출원 심사사무취급규정

규정 제20조의4가 「상표법 시행규칙」 제34조제3항을 인용하는데, 제34조는 제2항까지 있다.

> **국제상표등록출원 심사사무취급규정 제20조의4 제1항**: 상표법시행규칙 제34조제3항의 규정에 따라 추첨에 참여할 3인의 심사관을
>
> **상표법 시행규칙 제34조 제2항**: ② 심사관은 제1항에 따른 결정을 하려는 경우에는 지식재산처장에게 보고하고

대조 2026-12-12, Claude (klaw agent), scripts/ir_findings.py verify, 스냅샷 2026-12-09 · [#145](https://github.com/klaw-lean4/klaw-lean4/issues/145)[^f]

### C · 권한 충돌 · 문화유산 및 미술품 물납 심의에 관한 규정

제1항의 요건과 제2항의 요건이 함께 성립하는 상황에서 두 항이 같은 행위에 의무와 권한 없음을 준다(증인 상황). 요건이 실제로 함께 성립하는지는 판정하지 않는다.

> **문화유산 및 미술품 물납 심의에 관한 규정 제5조 제1항**: 문화체육관광부장관은 제4조에 따른 심의·의결에 따라 물납이 필요하다고 인정하는 경우에는 관할 세무서장에게 별지 제3호서식의 물납 심의 결과통지서에 심의에 활용된 자료를 첨부하여 물납을 요청해야 한다
>
> **문화유산 및 미술품 물납 심의에 관한 규정 제5조 제2항**: 문화체육관광부장관은 다음 각 호의 어느 하나에 해당하는 경우에는 물납을 요청할 수 없다

대조 2026-12-12, Claude (klaw agent), scripts/ir_findings.py verify, 스냅샷 2026-12-09 · [#145](https://github.com/klaw-lean4/klaw-lean4/issues/145)[^f]

### M · 정의 불일치 · 국토교통부 부패신고 처리 및 신고자 보호 등에 관한 규정

같은 조의 제4호와 제7호가 "공직자"를 서로 다른 문구로 정의한다.

> **국토교통부 부패신고 처리 및 신고자 보호 등에 관한 규정 제2조 제4호**: "공직자"란 국토교통부 소속 공무원 및 무기계약직 근로자 등 국토교통부 소속 모든 직원을 말한다.
>
> **국토교통부 부패신고 처리 및 신고자 보호 등에 관한 규정 제2조 제7호**: "공직자"란 「부패방지 및 국민권익위원회의 설치와 운영에 관한 법률」 제2조제3호의 어느 하나에 해당하는 자를 말한다.

대조 2026-12-12, Claude (klaw agent), scripts/ir_findings.py verify, 스냅샷 2026-12-09 · [#145](https://github.com/klaw-lean4/klaw-lean4/issues/145)[^f]

### M · 정의 불일치 · 계룡시 상수도 급수 조례

조례는 "급수공사"를 공사로, 시행규칙은 급수설치 일체로 정의한다.

> **계룡시 상수도 급수 조례 제2조 제2호**: "급수공사"란 급수설비의 신설, 개조, 수선 및 철거 등의 공사를 말한다.
>
> **계룡시 상수도 급수 조례 시행규칙 제2조 제2항**: "급수공사"라 함은 급수를 목적으로 배수관 또는 급수관으로부터 분기하여 설치한 급수관과 수도계량기 및 이에 직결된 하나의 급수전까지의 급수설치 일체를 말한다

대조 2026-12-12, Claude (klaw agent), scripts/ir_findings.py verify, 스냅샷 2026-12-09 · [#145](https://github.com/klaw-lean4/klaw-lean4/issues/145)[^f]

### M · 정의 불일치 · 고흥군 100원 택시 운행 및 이용주민 지원에 관한 조례

조례는 "마을 대표자"를 운영위원회 위원장으로, 시행규칙은 마을의 이·반장과 군수가 인정할 때 선정된 사람으로 정의한다.

> **고흥군 100원 택시 운행 및 이용주민 지원에 관한 조례 제2조 제3호**: "마을 대표자"란 100원 택시 운영위원회 위원장을 말한다.
>
> **고흥군 100원 택시 운행 및 이용주민 지원에 관한 조례 시행규칙 제8조**: 마을대표자란「고흥군 리·반 설치 및 운영조례」제5조에 따라 임명된 마을의 이·반장을 말하며, 군수가 필요하다고 인정할 경우 주민 의견 수렴을 통해 선정된

대조 2026-12-12, Claude (klaw agent), scripts/ir_findings.py verify, 스냅샷 2026-12-09 · [#145](https://github.com/klaw-lean4/klaw-lean4/issues/145)[^f]

### M · 정의 불일치 · 강원지방우정청 CS강사 운영에 관한 지침

같은 조의 제1항과 제2항이 "CS강사"를 서로 다른 문구로 정의한다.

> **강원지방우정청 CS강사 운영에 관한 지침 제2조 제1항**: "CS강사"라 함은 우체국 현장의 CS교육을 담당하는자를 말하며
>
> **강원지방우정청 CS강사 운영에 관한 지침 제2조 제2항**: "CS강사"라 함은 총괄국 CS 일상교육을 수행하는 강사를 말하며

대조 2026-12-12, Claude (klaw agent), scripts/ir_findings.py verify, 스냅샷 2026-12-09 · [#145](https://github.com/klaw-lean4/klaw-lean4/issues/145)[^f]

### M · 정의 불일치 · (새만금개발청) 기술자문위원회 운영규정

제11조와 제39조가 "재심의"를 서로 다른 문구로 정의한다.

> **(새만금개발청) 기술자문위원회 운영규정 제11조 제2항 제3호**: "재심의"란 의안을 심의한 결과 결함이 중대하여 일부 또는 전부를 재작성한 후 다시 심의를 받을 필요가 있다고 판단되는 의안에 대한 의결을 말한다.
>
> **(새만금개발청) 기술자문위원회 운영규정 제39조 제2항 제3호**: "재심의"란 원안대로 의결하는 것이 부적절하여 유보할 필요가 있다고 판단되는 경우를 말한다.

대조 2026-12-12, Claude (klaw agent), scripts/ir_findings.py verify, 스냅샷 2026-12-09 · [#145](https://github.com/klaw-lean4/klaw-lean4/issues/145)[^f]

### M · 정의 불일치 · 국립나주병원 의무기록관리규정

제2조는 "의무기록"을 문서 또는 정보로, 제11조는 기록된 상태로 정의한다.

> **국립나주병원 의무기록관리규정 제2조 제1항**: "의무기록"이라 함은 의사, 간호사, 의료기사 등의 의료직 종사자가 환자의 진료, 치료 및 결과에 관한 사항을 기록한 문서 또는 정보를 말한다
>
> **국립나주병원 의무기록관리규정 제11조 제1항**: "의무기록"이라 함은 입원기록에서 퇴원기록까지 진료의 모든 기록이 누락 없이 기록된 상태를 말한다

대조 2026-12-12, Claude (klaw agent), scripts/ir_findings.py verify, 스냅샷 2026-12-09 · [#145](https://github.com/klaw-lean4/klaw-lean4/issues/145)[^f]

목록에는 확인 10건, 거짓 3건이 있습니다(거짓 23%). 무작위로 뽑은 표본이 아니라서 전체 오탐률로 읽을 수 없습니다.[^f]

## 5. 한계, 리스크, 버그

### 형식화하지 못한 문장

| 코퍼스 | 원인 | 문장 단위 | 비중 | 많이 나온 끝말 |
|---|---|---:|---:|---|
| 법령·행정규칙 | 모르는 술어 | 40,686 | 47.17% | 등(2,384), 보칙(1,528), 관리(1,360), 사항(883), 운영(836) |
| 법령·행정규칙 | 문법에 맞는 읽기가 없음 | 33,979 | 39.39% |  |
| 법령·행정규칙 | 문장이 너무 김 | 7,040 | 8.16% |  |
| 법령·행정규칙 | 각 호의 문법 | 4,553 | 5.28% |  |
| 자치법규 | 모르는 술어 | 140,794 | 55.76% | 삭제(2,619), 경우(1,472), 사항(1,314), 사람(708), 이동&#93;(594) |
| 자치법규 | 문법에 맞는 읽기가 없음 | 95,058 | 37.65% |  |
| 자치법규 | 문장이 너무 김 | 9,265 | 3.67% |  |
| 자치법규 | 각 호의 문법 | 7,377 | 2.92% |  |

출처[^b]

### 열린 버그

| 이슈 | 제목 | 마일스톤 | 라벨 |
|---|---|---|---|
| [#208](https://github.com/klaw-lean4/klaw-lean4/issues/208) | 헌재 대조가 주문을 읽지 못함: 결정요지·사건 개요로 판단하고 「」 없는 법령명을 놓침 | 오탐 정리: 구조·정의·과태료 | bug, false-positive, status: in-progress |
| [#209](https://github.com/klaw-lean4/klaw-lean4/issues/209) | 법령 파서가 &lt;조문참고자료&gt;의 조 단위 개정·이동 표지를 버림 | 판정 정밀도와 집계 | bug, status: in-progress |
| [#214](https://github.com/klaw-lean4/klaw-lean4/issues/214) | 부칙이 정한 효력 기한이 지난 조항을 현행 규범으로 읽음 (근로기준법 제53조제3항 등) | 판정 정밀도와 집계 | bug, status: in-progress |
| [#304](https://github.com/klaw-lean4/klaw-lean4/issues/304) | 문장층: '"…"이라는 표시'의 '이라는'이 주어로 읽힘 | 판정 정밀도와 집계 | bug, status: todo |
| [#306](https://github.com/klaw-lean4/klaw-lean4/issues/306) | 민감 정보 훅의 자체 시험이 실패함: 사설 대역 IP 를 패턴은 빼고 시험은 막기를 기대 | 없음 | area: infra, bug, status: todo |
| [#343](https://github.com/klaw-lean4/klaw-lean4/issues/343) | 문장층: '타인의 주거나'의 명사 '주거'가 '주다'의 활용으로 읽혀 나열에서 빠짐 | 없음 | bug, status: in-progress |

전체 6건 가운데 앞의 6건입니다. 릴리스를 막는 것, 마일스톤이 있는 것 순서입니다.[^g]

### 알려진 한계

klaw-lean4 README의 글입니다.[^l]

> 원문을 논리식으로 옮기는 단계가 충실한지는 증명하지 않고 측정합니다. 판례와 해석례를 테스트로 쓰고, 문법이 읽지 못한 문장은 "형식화 실패"로 따로 셉니다. 위임 미이행처럼 인용 번호만으로 판단할 수 없는 유형은 M 등급 후보로만 냅니다.
>
> **구조 신호(A) 수에는 링커·파서 오탐이 섞여 있습니다.** A는 "생성기가 읽은 조문 표에 인용 대상이 없다"를 커널이 확인한 것이고, 표와 인용 연결을 옳게 읽었는지는 커널 밖입니다(아래 [등급 체계](https://github.com/klaw-lean4/klaw-lean4/blob/develop/README.md)). 2026-12-09 스냅샷 빌드를 원문과 대조한 결과는 다음과 같습니다([#145](https://github.com/klaw-lean4/klaw-lean4/issues/145)).
> - 법령·행정규칙 A 인용 결함(없는 조·항·호·목) 13,419건에서 무작위 30건을 대조했습니다. 원문과 맞는 것은 8건, 다른 문서 인용을 자기 법으로 이은 것이 12건, 별표·표 안의 호를 잘못 읽은 것이 4건, 원문 조문이 빈 것이 1건, 가르기 어려운 것이 5건입니다([#265](https://github.com/klaw-lean4/klaw-lean4/issues/265), [#220](https://github.com/klaw-lean4/klaw-lean4/issues/220)).
> - 자치법규 A 145,307건 가운데 120,515건은 "별표 목록에 없는 인용"이고, 그 대부분은 자치법규 XML의 별표 구분·번호를 첨부 순번으로 읽은 탓입니다([#252](https://github.com/klaw-lean4/klaw-lean4/issues/252)).
>
> 이 이슈들을 고친 뒤 다시 빌드한 수로 위 표를 바꿉니다.

## 6. 진행 상황

- **전체 빌드 실패**: 2026-12-13 20:31, 커밋 [`8d1c3ec`](https://github.com/klaw-lean4/klaw-lean4/commit/8d1c3ec017cc034370b33f4f2a1fc8b7568161c7). 지표는 앞 빌드의 값입니다.[^x]

### 마일스톤

| 마일스톤 | 닫힌 이슈 | 열린 이슈 | 진척 |
|---|---:|---:|---:|
| check.sh·빌드 신뢰성 | 28 | 8 | 78% |
| 오탐 정리: 구조·정의·과태료 | 18 | 3 | 86% |
| 운영: 이슈·라벨 체계 | 21 | 0 | 100% |
| 저장소 공개 마무리 | 5 | 0 | 100% |
| 판정 정밀도와 집계 | 31 | 13 | 70% |

### 머지된 PR 147건

- [#339](https://github.com/klaw-lean4/klaw-lean4/pull/339) docs: 에이전트 절차서 및 PR 양식을 Rust 기본 파이프라인 기준으로 통일 (#338)
- [#337](https://github.com/klaw-lean4/klaw-lean4/pull/337) rust: 열린 Rust 파이프라인·공유 파싱 캐시·다단계 병렬화 PR 통합 (#180, #328, #331)
- [#335](https://github.com/klaw-lean4/klaw-lean4/pull/335) ops: Rust OS-Wide 동적 시스템 큐(klaw-queue-rs) 구현 및 Discord 관제 현황판 고도화 (#334)
- [#327](https://github.com/klaw-lean4/klaw-lean4/pull/327) 법령 DB: PostgreSQL 원본 스키마·적재기·백업 검증 및 Elasticsearch(nori) 동기화 (#147)
- [#312](https://github.com/klaw-lean4/klaw-lean4/pull/312) 문장층: '취소 또는 정지할 수 있다'처럼 이어진 술어를 읽음 (#308)
- [#321](https://github.com/klaw-lean4/klaw-lean4/pull/321) 문장층: 읽지 못한 문장에만 쓰는 표기 규칙 표와 갱신안 게이트 도구 (#273)
- [#323](https://github.com/klaw-lean4/klaw-lean4/pull/323) 부칙이 정한 효력 기한이 지난 조항을 신호로 내고 충돌 짝에서 뺌 (#214)
- [#326](https://github.com/klaw-lean4/klaw-lean4/pull/326) ci: Copilot Setup Steps의 runs-on을 klaw-copilot으로 수정 (#325)
- [#320](https://github.com/klaw-lean4/klaw-lean4/pull/320) ci: PR 커밋 작성자·Co-authored-by 공용 에이전트 이메일 차단 (#319)
- [#307](https://github.com/klaw-lean4/klaw-lean4/pull/307) 문장층: 어미 '-거나'를 앞말과 관계없이 연결 어미로 태깅 (#303)
- [#315](https://github.com/klaw-lean4/klaw-lean4/pull/315) 증분 빌드: 코드가 바뀌면 옛 문장층·파스 결과를 다시 쓰지 않는다 (#300)
- [#324](https://github.com/klaw-lean4/klaw-lean4/pull/324) Actions 빌드 병렬 처리: klaw-queue --serial-on-heavy 및 server-check 복수 러너 대응 (#322)
- [#314](https://github.com/klaw-lean4/klaw-lean4/pull/314) 과태료: 금액 정규식이 긴 숫자 줄에서 지수 시간으로 되돌아가지 않게 한다 (#240)
- [#305](https://github.com/klaw-lean4/klaw-lean4/pull/305) 검사·감사 결정성: covers_detail 증인 순서, junyongCycle SCC 정규화, 다중 바이트 XML 감사 (#202, #206, #235)
- [#296](https://github.com/klaw-lean4/klaw-lean4/pull/296) psi-guard: 없는 cgroup 건너뜀, PSI 경보 가용 메모리 문턱 (#295)
- [#313](https://github.com/klaw-lean4/klaw-lean4/pull/313) 빌드: 기준일 뒤 시행 법령도 문장층 파일을 쓰고, 문장층 실패는 실패로 끝낸다 (#299)
- [#298](https://github.com/klaw-lean4/klaw-lean4/pull/298) 빌드 알림 채널: 카테고리마다 메시지 하나를 고치고 기록은 스레드로 (#297)
- [#317](https://github.com/klaw-lean4/klaw-lean4/pull/317) docs: GitHub noreply 이메일 형식 명시 및 workflow.md 안내 수정 (#316)
- [#274](https://github.com/klaw-lean4/klaw-lean4/pull/274) 모든 원문 유형에 규범 분석·충돌 검사·Lean 검증, slice의 조각 기준 (#258, #261)
- [#311](https://github.com/klaw-lean4/klaw-lean4/pull/311) TEAM.md: 일을 끝낼 때 vault 노트를 확인 (#290)

나머지 127건은 [GitHub](https://github.com/klaw-lean4/klaw-lean4/pulls?q=is%3Aclosed)에 있습니다.

### 닫힌 이슈 142건

- [#338](https://github.com/klaw-lean4/klaw-lean4/issues/338) docs: 에이전트 절차서 및 PR 양식을 Rust 기본 파이프라인 기준으로 통일
- [#331](https://github.com/klaw-lean4/klaw-lean4/issues/331) rust: 남은 파이프라인 모듈(kdeleg·kquorum·kdocs·kbuild) 포팅 및 빌드 병렬화·최적화 (#180 후속)
- [#328](https://github.com/klaw-lean4/klaw-lean4/issues/328) 전체 코퍼스 빌드: 자치법규 조각마다 같은 문맥 법령 12만 건을 다시 파싱한다
- [#334](https://github.com/klaw-lean4/klaw-lean4/issues/334) ops: Rust 기반 운영체제 전반 동적 리소스 큐(klaw-queue-rs) 및 Discord 관제 대시보드 개편
- [#147](https://github.com/klaw-lean4/klaw-lean4/issues/147) 법령 DB: 서버 메모리 측정 후 PostgreSQL 원본 + Elasticsearch 검색 구축 (#127)
- [#308](https://github.com/klaw-lean4/klaw-lean4/issues/308) 문장층: '취소 또는 정지할 수 있다'처럼 서술 명사가 또는·및으로 이어진 술어를 읽지 못함 (#192 후속)
- [#273](https://github.com/klaw-lean4/klaw-lean4/issues/273) 파싱 실패 문장에서 정규화 규칙 갱신안을 받아 게이트로 거르는 도구와 규칙 표
- [#325](https://github.com/klaw-lean4/klaw-lean4/issues/325) CI: Copilot Setup Steps 워크플로우가 self-hosted 라벨 불일치로 queued에 멈춤
- [#319](https://github.com/klaw-lean4/klaw-lean4/issues/319) CI: PR 커밋 작성자·Co-authored-by 공용 에이전트 이메일 차단으로 기여자 분리
- [#303](https://github.com/klaw-lean4/klaw-lean4/issues/303) 문장층: '거치거나·받거나·있거나'가 명사 + '나'로 읽혀 앞 절의 서술어가 목적어·조건에 묶임
- [#300](https://github.com/klaw-lean4/klaw-lean4/issues/300) 증분 빌드: 파서·판례 코드가 바뀌어도 옛 문장층·판례 결과를 다시 씀
- [#301](https://github.com/klaw-lean4/klaw-lean4/issues/301) 모든 종류의 스냅샷 데이터 파싱
- [#322](https://github.com/klaw-lean4/klaw-lean4/issues/322) Actions 빌드 병렬 처리: 자원 여유·대규모 빌드 부재 시 server-check 병렬 실행
- [#240](https://github.com/klaw-lean4/klaw-lean4/issues/240) kfine MONEY 정규식이 개정 날짜 목록에서 지수 시간 역추적
- [#235](https://github.com/klaw-lean4/klaw-lean4/issues/235) source_audit: 다중 바이트 인코딩 선언 XML 하나로 감사 단계가 멈춘다
- [#206](https://github.com/klaw-lean4/klaw-lean4/issues/206) junyongCycle 결함의 순서와 대표 조문이 PYTHONHASHSEED에 따라 달라짐 (set 순회 DFS)
- [#202](https://github.com/klaw-lean4/klaw-lean4/issues/202) covers_detail 증인이 PYTHONHASHSEED에 따라 달라짐 (set 순회)
- [#295](https://github.com/klaw-lean4/klaw-lean4/issues/295) psi-guard: 없는 유닛을 멈추려다 실패하고, 메모리가 넉넉할 때도 PSI만으로 crit 를 깜빡인다
- [#299](https://github.com/klaw-lean4/klaw-lean4/issues/299) 빌드: 기준일 뒤 시행 법령·문장층 예외가 결과에서 조용히 빠지고, 자치법규 요약에 문맥 법령이 섞임
- [#297](https://github.com/klaw-lean4/klaw-lean4/issues/297) 빌드 알림 채널: 카테고리마다 메시지 하나를 고치고 기록은 스레드로

나머지 122건은 [GitHub](https://github.com/klaw-lean4/klaw-lean4/issues?q=is%3Aclosed)에 있습니다.

이 절의 수는 GitHub 기록에서 셌습니다.[^g]

## 7. 이번 기간 코멘트

<!-- 코멘트 시작: 이 줄과 끝 줄 사이만 사람이 고칩니다 -->

<!-- 코멘트 끝 -->

## 출처

[^m]: 이 보고서 레포의 `data/metrics.jsonl`, 마지막 줄의 커밋 [`ea1fdf0`](https://github.com/klaw-lean4/klaw-lean4/commit/ea1fdf0186120d818e790497e72626d778b915b7)
[^b]: 이 보고서 레포의 `data/build.json`, 커밋 [`ea1fdf0`](https://github.com/klaw-lean4/klaw-lean4/commit/ea1fdf0186120d818e790497e72626d778b915b7)
[^f]: klaw-lean4의 [`docs/ir-report/findings.jsonl`](https://github.com/klaw-lean4/klaw-lean4/blob/develop/docs/ir-report/findings.jsonl). 마지막 빌드와 맞춰 본 결과는 이 보고서 레포의 `data/findings.jsonl`
[^g]: [klaw-lean4/klaw-lean4](https://github.com/klaw-lean4/klaw-lean4) 의 이슈와 PR, 읽은 때 2026-12-13 20:40
[^l]: klaw-lean4의 [`README.md`](https://github.com/klaw-lean4/klaw-lean4/blob/develop/README.md) "한계" 절과 코퍼스 표 아래 주의
[^x]: 이 보고서 레포의 `data/failures.jsonl`
