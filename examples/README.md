# Orca LED 테마 예제

[theme.json](theme.json)은 Orca LED 1.0.0의 기본값을 담은 예제입니다. 실제 기기 정보나 사용자 설정은 들어 있지 않습니다. 파일을 열어도 키보드로 전송되지 않습니다.

**⌨ LED → 색상과 효과 설정…** 메뉴에서 값을 바꾸고 **저장 및 적용**을 누르면 앱이 `runtime/theme.json`을 갱신합니다. 설치 앱은 `~/Library/Application Support/Orca LED/` 아래에, 개발 앱은 저장소 안에 이 폴더를 둡니다.

## 기본 상태

| `state` | 상태 | `color` | `effect` | `period_ms` |
|---:|---|---|---|---:|
| 1 | 대기 | `#2A2A2A` | `solid` | 2400 |
| 2 | 진행 중 | `#0033FF` | `breathe` | 2400 |
| 3 | 질문·승인 대기 | `#FF5A00` | `double` | 2400 |
| 4 | 완료 | `#0CFF00` | `blink` | 2400 |
| 5 | 오류 | `#FF0000` | `triple` | 2800 |
| 6 | 확인 불가 | `#9600DC` | `blink` | 2400 |
| 7 | 완료 · 확인함 | `#0CFF00` | `solid` | 2400 |

미할당 키(0)는 항상 꺼지며 테마에 넣지 않습니다. 상태 7은 [USB로 테마 프로토콜 2를 확인](../docs/public/INSTALL.md#5-색상과-효과)한 뒤 별도로 표시됩니다. 그 전에는 상태 4로 전송합니다.

## 파일 형식

- `schema`는 정수 `1`입니다. 저장할 때마다 `revision`에 새 UUID를 씁니다.
- `global_brightness`는 0~255입니다. 기본값은 72(약 28%)입니다. 각 상태의 `brightness`는 0~100%이며 기본값은 100입니다.
- `states`에는 1~7번을 각각 한 번씩 넣습니다. 예전 6개 상태 파일을 읽을 때는 완료 색상과 밝기를 그대로 쓰고 상태 7의 효과를 `solid`로 채웁니다.
- `color`는 `#RRGGBB`이고, `effect`는 위 표에 나온 다섯 효과와 `off` 중에서 고릅니다.
- `period_ms`는 800~10000 범위에서 100ms 단위로 지정합니다. `solid`와 `off`도 이 필드를 포함합니다.

[README](../README.md) · [전송과 문제 해결](../docs/public/USAGE.md#색상과-효과-바꾸기) · [테마 검증 코드](../orca_led/theme.py)
