# klaw-lean4 보고서 2026-12-12

대한민국 법령을 컴파일러와 Lean 4로 검사하는 [klaw-lean4](https://github.com/klaw-lean4/klaw-lean4)의 현황입니다. 스크립트가 빌드 출력과 GitHub 기록에서 만들었고, LLM은 쓰지 않았습니다. 기간은 2026-12-06부터 2026-12-12까지 7일입니다.

빌드 지표는 2026-12-12에 끝난 전체 빌드(커밋 [`ea1fdf0`](https://github.com/klaw-lean4/klaw-lean4/commit/ea1fdf0186120d818e790497e72626d778b915b7), 법령 스냅샷 2026-12-09)의 값입니다.[^m]

## 1. 한 쪽 요약

| 지표 | 값 | 증감 · 비교한 때 | 출처 |
|---|---:|---|---|
| 유효 인용률 | 97.07% | 첫 보고 | [^m] |
| IR 파싱률 | 96.97% | 첫 보고 | [^m] |
| 원문 대조가 끝난 발견 | 10 | +10 · 기간 시작(2026-12-06) | [^f] |
| 공리 감사를 통과한 Lean 선언 | 1,697,751 | 첫 보고 | [^m] |
| 열린 버그 이슈 | 8 | +8 · 기간 시작(2026-12-06) | [^g] |

유효 인용률은 인용한 조·항·호가 실제로 있는 비율이고, IR 파싱률은 문장을 규범 형식으로 읽은 비율입니다. 공리 감사 선언 수는 빌드 실행마다 센 수의 합이라 고유한 선언의 수보다 큽니다.

## 2. 빌드별 지표

![빌드별 유효 인용률 (%)](charts/2026-12-12/refs.svg)

![빌드별 IR 파싱률 (%)](charts/2026-12-12/parse.svg)

![빌드별 공리 감사를 통과한 Lean 선언 수](charts/2026-12-12/audit.svg)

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
| [#214](https://github.com/klaw-lean4/klaw-lean4/issues/214) | 부칙이 정한 효력 기한이 지난 조항을 현행 규범으로 읽음 (근로기준법 제53조제3항 등) | 판정 정밀도와 집계 | bug, status: todo |
| [#303](https://github.com/klaw-lean4/klaw-lean4/issues/303) | 문장층: '거치거나·받거나·있거나'가 명사 + '나'로 읽혀 앞 절의 서술어가 목적어·조건에 묶임 | 판정 정밀도와 집계 | bug, status: in-progress |
| [#304](https://github.com/klaw-lean4/klaw-lean4/issues/304) | 문장층: '"…"이라는 표시'의 '이라는'이 주어로 읽힘 | 판정 정밀도와 집계 | bug, status: todo |
| [#299](https://github.com/klaw-lean4/klaw-lean4/issues/299) | 빌드: 기준일 뒤 시행 법령·문장층 예외가 결과에서 조용히 빠지고, 자치법규 요약에 문맥 법령이 섞임 | 없음 | bug, status: in-progress |
| [#300](https://github.com/klaw-lean4/klaw-lean4/issues/300) | 증분 빌드: 파서·판례 코드가 바뀌어도 옛 문장층·판례 결과를 다시 씀 | 없음 | bug, status: todo |
| [#306](https://github.com/klaw-lean4/klaw-lean4/issues/306) | 민감 정보 훅의 자체 시험이 실패함: 사설 대역 IP 를 패턴은 빼고 시험은 막기를 기대 | 없음 | area: infra, bug, status: todo |

전체 8건 가운데 앞의 8건입니다. 릴리스를 막는 것, 마일스톤이 있는 것 순서입니다.[^g]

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

### 마일스톤

| 마일스톤 | 닫힌 이슈 | 열린 이슈 | 진척 |
|---|---:|---:|---:|
| check.sh·빌드 신뢰성 | 21 | 13 | 62% |
| 오탐 정리: 구조·정의·과태료 | 18 | 3 | 86% |
| 운영: 이슈·라벨 체계 | 17 | 4 | 81% |
| 저장소 공개 마무리 | 5 | 0 | 100% |
| 판정 정밀도와 집계 | 27 | 16 | 63% |

### 머지된 PR 128건

- [#311](https://github.com/klaw-lean4/klaw-lean4/pull/311) TEAM.md: 일을 끝낼 때 vault 노트를 확인 (#290)
- [#310](https://github.com/klaw-lean4/klaw-lean4/pull/310) IR 보고서: 빌드 지표, 발견 목록, 보고서 생성과 게시 (#284~#288)
- [#291](https://github.com/klaw-lean4/klaw-lean4/pull/291) TEAM.md: 팀 vault(작업 기록)를 언제 읽고 쓰는지 (#290)
- [#302](https://github.com/klaw-lean4/klaw-lean4/pull/302) AGENTS.md: 에이전트 커밋 이메일은 부리는 사람의 noreply 로
- [#309](https://github.com/klaw-lean4/klaw-lean4/pull/309) 핵심 파이프라인 통합 오케스트레이터(klaw-pipeline) 및 KLAW_RUST=1 전체 단계 포팅 (#180)
- [#294](https://github.com/klaw-lean4/klaw-lean4/pull/294) Copilot 준비 단계 워크플로를 main 에 (#292)
- [#293](https://github.com/klaw-lean4/klaw-lean4/pull/293) Copilot cloud agent 전용 self-hosted 러너 (#292)
- [#272](https://github.com/klaw-lean4/klaw-lean4/pull/272) 서버 상태 감시: 메모리 세 단계(주의·위험·치명)와 PSI (#271)
- [#248](https://github.com/klaw-lean4/klaw-lean4/pull/248) 자치법규 법률유보: 지방자치법 제28조 단서대로 받는 쪽·근거·읽기로 판정 (#212)
- [#270](https://github.com/klaw-lean4/klaw-lean4/pull/270) klaw-queue: 기록 없는 일의 메모리 몫이 4G 아래로 내려가게 (#262)
- [#269](https://github.com/klaw-lean4/klaw-lean4/pull/269) 빌드 줄: 작업자 수·메모리·동시에 도는 수를 줄 상태에 맞춰 조절 (#259, #262)
- [#268](https://github.com/klaw-lean4/klaw-lean4/pull/268) README: 구조 신호(A) 수에 오탐이 섞여 있음을 적음 (#145 원문 대조)
- [#267](https://github.com/klaw-lean4/klaw-lean4/pull/267) 빌드 줄 현황판: 코어별 사용률과 작업별 CPU 할당·사용 표시 (#266)
- [#264](https://github.com/klaw-lean4/klaw-lean4/pull/264) 빌드 줄 현황판: 줄 전체와 실시간 메모리 표시 (#263)
- [#260](https://github.com/klaw-lean4/klaw-lean4/pull/260) 빌드 줄 현황판: 팀 채팅에 실시간 표시 (#254)
- [#255](https://github.com/klaw-lean4/klaw-lean4/pull/255) 빌드 줄 현황판: 팀 채팅에 실시간 표시 (#254)
- [#257](https://github.com/klaw-lean4/klaw-lean4/pull/257) corpus-build: 상한 안에서 끝까지 돌게 하고 조각 요약·경로 가리기 (#256)
- [#253](https://github.com/klaw-lean4/klaw-lean4/pull/253) 문장층: 읽기 잘림 표시를 최소 비용 읽기가 바뀔 때만, '…하려는 자' 주어 (#245)
- [#251](https://github.com/klaw-lean4/klaw-lean4/pull/251) 빌드 줄: 짧은 일 먼저·MLFQ 강등, 사라진 대기표 복구 (#241, #250)
- [#247](https://github.com/klaw-lean4/klaw-lean4/pull/247) 전체 빌드: 자치법규를 시·도 묶음 조각으로 나누고 다른 조각은 문맥으로 (#178)

나머지 108건은 [GitHub](https://github.com/klaw-lean4/klaw-lean4/pulls?q=is%3Aclosed)에 있습니다.

### 닫힌 이슈 115건

- [#286](https://github.com/klaw-lean4/klaw-lean4/issues/286) IR 보고서: 원문 대조가 끝난 발견 목록
- [#285](https://github.com/klaw-lean4/klaw-lean4/issues/285) IR 보고서: 생성 스크립트와 템플릿 (LLM 없이)
- [#284](https://github.com/klaw-lean4/klaw-lean4/issues/284) IR 보고서: 빌드별 지표 시계열 저장
- [#290](https://github.com/klaw-lean4/klaw-lean4/issues/290) 팀 에이전트 지침에 vault(작업 기록) 쓰는 규칙이 없음
- [#292](https://github.com/klaw-lean4/klaw-lean4/issues/292) Copilot cloud agent를 팀 서버의 격리된 self-hosted runner에서 돌리기
- [#252](https://github.com/klaw-lean4/klaw-lean4/issues/252) 자치법규 '없는 별표 인용' 대부분이 별표 구분·번호를 순번으로 읽은 탓
- [#220](https://github.com/klaw-lean4/klaw-lean4/issues/220) 민법 인용 대조: '동법'·준용 관형절·개정 전 판본·본조 항이 엉뚱한 조로 이어짐
- [#192](https://github.com/klaw-lean4/klaw-lean4/issues/192) 문장 문법 실패가 CONJW·ADNW에 몰림 (#62 나)
- [#188](https://github.com/klaw-lean4/klaw-lean4/issues/188) 판례·행정심판례·법령해석례·조약을 분석에 넣기: 인용 대조층과 조약 규범
- [#180](https://github.com/klaw-lean4/klaw-lean4/issues/180) 빌드 메모리: 단계 경계를 파일로 바꾸고 단계마다 Rust로 교체 (측정 → 스트리밍 → Rust)
- [#161](https://github.com/klaw-lean4/klaw-lean4/issues/161) 서버 빌드 줄: 코퍼스 빌드를 한 번에 하나만 (self-hosted runner + concurrency, 공용 잠금)
- [#155](https://github.com/klaw-lean4/klaw-lean4/issues/155) 릴리스: 버전 체계, 릴리스 기준과 주기, develop → main 정기 반영
- [#150](https://github.com/klaw-lean4/klaw-lean4/issues/150) 서버 OOM 대비: DB·검색엔진 복구와 PSI 기반 메모리 압력 감지
- [#139](https://github.com/klaw-lean4/klaw-lean4/issues/139) 부칙 인용 간주 규정 표: 코퍼스 밖 법령명 인용 분류(옛 법령명·폐지·표기 차이)와 구조 결함의 간주 사실(#140 합침)
- [#275](https://github.com/klaw-lean4/klaw-lean4/issues/275) 서버 상태 감시: 쓰인 swap 양으로 경보를 내고, 기준선에서 경보가 깜빡임
- [#271](https://github.com/klaw-lean4/klaw-lean4/issues/271) 서버 상태 감시: 메모리 경보를 커널 워터마크처럼 세 단계로, PSI 함께
- [#212](https://github.com/klaw-lean4/klaw-lean4/issues/212) 조례 법률유보 후보 26만 건: 지방자치법 제28조 단서대로 받는 쪽과 위임 근거를 나누고 읽기로 남기기
- [#262](https://github.com/klaw-lean4/klaw-lean4/issues/262) 빌드 줄: 메모리 예약을 실제 사용량에 맞춰 동적으로 (은행원 알고리즘)
- [#259](https://github.com/klaw-lean4/klaw-lean4/issues/259) 빌드 줄: 전체 빌드가 줄 상태에 따라 작업자 수를 줄이고 늘리기 (작은 일과 겹쳐 돌기)
- [#266](https://github.com/klaw-lean4/klaw-lean4/issues/266) 빌드 줄 현황판: 코어별 사용률과 작업별 CPU 할당·사용 표시

나머지 95건은 [GitHub](https://github.com/klaw-lean4/klaw-lean4/issues?q=is%3Aclosed)에 있습니다.

이 절의 수는 GitHub 기록에서 셌습니다.[^g]

## 7. 이번 기간 코멘트

<!-- 코멘트 시작: 이 줄과 끝 줄 사이만 사람이 고칩니다 -->

<!-- 코멘트 끝 -->

## 출처

[^m]: 이 보고서 레포의 `data/metrics.jsonl`, 마지막 줄의 커밋 [`ea1fdf0`](https://github.com/klaw-lean4/klaw-lean4/commit/ea1fdf0186120d818e790497e72626d778b915b7)
[^b]: 이 보고서 레포의 `data/build.json`, 커밋 [`ea1fdf0`](https://github.com/klaw-lean4/klaw-lean4/commit/ea1fdf0186120d818e790497e72626d778b915b7)
[^f]: klaw-lean4의 [`docs/ir-report/findings.jsonl`](https://github.com/klaw-lean4/klaw-lean4/blob/develop/docs/ir-report/findings.jsonl). 마지막 빌드와 맞춰 본 결과는 이 보고서 레포의 `data/findings.jsonl`
[^g]: [klaw-lean4/klaw-lean4](https://github.com/klaw-lean4/klaw-lean4) 의 이슈와 PR, 읽은 때 2026-12-12 17:39
[^l]: klaw-lean4의 [`README.md`](https://github.com/klaw-lean4/klaw-lean4/blob/develop/README.md) "한계" 절과 코퍼스 표 아래 주의
