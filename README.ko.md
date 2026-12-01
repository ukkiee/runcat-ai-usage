# runcat-ai-usage

[English](README.md) | **한국어**

**Claude Code**와 **Codex**의 남은 한도 — 세션 / 주간 / 모델별 한도와 리셋까지 남은 시간 — 를 [RunCat Neo](https://github.com/runcat-dev/RunCatNeo) 대시보드 카드와 메뉴바 미터로 보여줍니다.

```
Claude                         메뉴바: 55% · 55%
  claude: Max 20x

  현재 세션: 55% 남음
  ▓▓▓▓▓░░░░░
  재설정: 1시간 53분 후

  주간 한도: 55% 남음
  ▓▓▓▓▓░░░░░
  재설정: 4일 9시간 후

  Fable: 55% 남음
  ▓▓▓▓▓░░░░░
  재설정: 4일 9시간 후

  마지막 업데이트: 지금
```

라벨은 macOS 시스템 언어에 따라 한국어/영어로 자동 전환됩니다 ([설정](#설정) 참고).

## 동작 원리

RunCat Neo는 로컬 JSON 파일을 커스텀 메트릭 카드로 렌더링할 수 있습니다. 이 프로젝트는 작은 파이썬 폴러를 담고 있고, `launchd` 에이전트가 `runcat-poll.py`를 통해 5분마다 실행합니다. 실행할 때마다:

1. **이미 이 맥에 있는 OAuth 자격증명을 재사용**합니다(별도 로그인 불필요):
   - **Claude** — 로그인 키체인(`Claude Code-credentials`)에서 Apple 서명된 `security` CLI로 읽고, Claude Code가 자격증명을 파일에 두는 환경(헤드리스·원격 로그인)에서는 `~/.claude/.credentials.json`으로 폴백. `RUNCAT_CLAUDE_HOMES`를 지정했다면 나열된 Claude 홈마다 같은 방식으로 읽음([여러 Claude 계정](#여러-claude-계정) 참고)
   - **Codex** — `~/.codex/auth.json`에서 읽고, `RUNCAT_CODEX_HOMES`를 지정했다면 나열된 Codex 홈마다 각자의 `auth.json`에서 읽음([여러 Codex 계정](#여러-codex-계정) 참고)
2. 각 서비스의 **전용 usage 엔드포인트**를 호출합니다. 모델 요청이 **아니라** 단순 메타데이터 `GET`이라 **토큰을 전혀 소모하지 않고** rate limit에도 영향을 주지 않습니다:
   - Claude: `GET https://api.anthropic.com/api/oauth/usage`
   - Codex: `GET https://chatgpt.com/backend-api/wham/usage`
3. 각 Claude 홈(기본값 `~/.claude`)과 각 Codex 홈(기본값 `~/.codex`)에 `runcat-usage.json`을 씁니다. RunCat Neo가 이 파일들을 감시하다가 변경되면 카드를 갱신합니다.

표시되는 값은 공식 앱이 보여주는 것과 동일한 **계정 단위 실측값**이며, 앱이 꺼져 있어도 조회됩니다.

> 크레딧: usage 엔드포인트와 OAuth 세부사항은 동일한 역설계 조회를 수행하는 메뉴바 앱 [`openusage`](https://github.com/robinebers/openusage)에서 배웠습니다.

## 요구 사항

- macOS
- `python3` (표준 라이브러리만 사용 — `pip install` 불필요)
- [RunCat Neo](https://github.com/runcat-dev/RunCatNeo)
- **Claude Code**(`~/.claude`) 또는 **Codex**(`~/.codex`)에 로그인되어 있을 것 — 둘 중 하나만 있어도 됩니다

## 설치

```sh
git clone https://github.com/ukkiee/runcat-ai-usage.git
cd runcat-ai-usage
./install.sh
```

그다음 **RunCat Neo → Settings → Metrics → Custom Metrics → Add Custom Metrics Source**에서 아래 두 파일을 추가합니다:

- `~/.claude/runcat-usage.json` (Claude Code)
- `~/.codex/runcat-usage.json` (Codex)

메뉴바에 값을 표시하려면 Metrics Bar를 클릭해 해당 소스의 토글을 켜세요.

`install.sh`는 클론한 폴더의 폴러를 5분마다 실행하는 `launchd` 에이전트를 만듭니다(`RunAtLoad`로 즉시 1회 실행). 주기를 바꾸려면 `RUNCAT_POLL_INTERVAL=600 ./install.sh`처럼 실행하세요.

### 여러 Codex 계정

Codex 계정을 홈 디렉터리별로 나눠 쓰고 있다면(예: `CODEX_HOME=~/.codex2 codex`), 설치할 때 모든 홈을 나열합니다:

```sh
RUNCAT_CODEX_HOMES="~/.codex,~/.codex2" ./install.sh
```

홈마다 자기 `auth.json` 옆에 카드가 따로 생기므로, RunCat Neo에 `~/.codex2/runcat-usage.json`도 추가해야 합니다. `~/.codex`가 아닌 홈의 카드는 카드 첫 행에 디렉터리 이름이 붙습니다(`codex2: Pro 5x`). 홈을 자동으로 찾지는 않습니다. 자동으로 찾으면 `auth.json` 백업 사본까지 토큰을 갱신하게 되고, 그러면 실제 로그인이 풀리기 때문입니다.

### 여러 Claude 계정

설정 디렉터리를 따로 둔 Claude Code 로그인을 하나 더 쓰고 있다면(예: `CLAUDE_CONFIG_DIR=$HOME/.claude-sub claude`), 설치할 때 모든 홈을 나열합니다:

```sh
RUNCAT_CLAUDE_HOMES="~/.claude,~/.claude-sub" ./install.sh
```

RunCat Neo에 `~/.claude-sub/runcat-usage.json`도 추가해야 하고, 카드 첫 행은 `claude-sub: Max 20x`가 됩니다. Claude Code는 이 로그인을 디렉터리 경로의 해시가 붙은 키체인 항목(`Claude Code-credentials-<16진수 8자리>`)에 저장합니다. 그래서 `CLAUDE_CONFIG_DIR`은 끝에 `/` 없이, 심링크를 거치지 않은 절대 경로여야 합니다. 그렇지 않으면 폴러가 존재하지 않는 항목을 찾게 됩니다. 그 로그인의 토큰이 만료되면 기본 로그인과 마찬가지로 그 디렉터리로 Claude Code를 몇 초 띄워 갱신합니다([인증과 안전성](#인증과-안전성) 참고).

카드 첫 행에는 디렉터리 이름이 붙습니다(`claude: Max 20x`, `claude-sub: Max 20x`). 이름을 직접 정하려면 `이름=경로`로 적습니다. 예를 들어 `RUNCAT_CLAUDE_HOMES="personal=~/.claude,~/.claude-sub"`이면 `personal: Max 20x`가 됩니다. 이름은 카드 표시만 바꾸고, 키체인 항목은 여전히 경로로 찾습니다.

다시 설치할 때는 예전에 지정한 변수(`RUNCAT_CLAUDE_HOMES`, `RUNCAT_CODEX_HOMES`)를 모두 다시 넘기세요. `install.sh`가 에이전트를 처음부터 새로 쓰기 때문입니다.

### 모델별 한도 숨기기

`Fable` 같은 모델별 주간 한도는 명령 하나로 모든 카드에서 숨기고 다시 보이게 할 수 있습니다:

```sh
./toggle.sh Fable   # 숨기기, 한 번 더 실행하면 다시 표시
```

네트워크 요청 없이 마지막 폴링 결과로 카드를 바로 다시 그립니다. 선택은 `~/.config/runcat-ai-usage/settings.json`에 저장되고, 숨긴 동안에도 폴러는 그 한도를 계속 기록하므로 다시 켤 때도 바로 나타납니다. 숨길 수 있는 건 모델별 한도뿐이고, 현재 세션과 주간 한도는 항상 표시됩니다. 오타처럼 카드에 없는 이름은 거부됩니다.

### SwiftBar 메뉴바

[SwiftBar](https://github.com/swiftbar/SwiftBar)로 계정마다 메뉴바 항목을 따로 띄울 수 있습니다. 예를 들어 `claude-sub 61%`처럼 계정 이름과, 현재 세션·주간 한도 중 더 적게 남은 쪽의 남은 비율이 표시됩니다. 드롭다운에는 한도별 남은 비율과 재설정 시각, 측정 시점, "지금 다시 읽기" 항목이 있습니다.

```sh
brew install --cask swiftbar
./swiftbar.sh        # 계정마다 플러그인을 ~/.config/runcat-ai-usage/swiftbar 에 씀
```

그다음 SwiftBar의 플러그인 폴더로 그 폴더를 고르세요(폴더 선택 창에서 ⌘⇧G를 누르고 경로 붙여넣기). 플러그인은 폴러가 이미 저장한 값만 읽으므로 네트워크 요청이 없고, 1분마다 다시 그립니다. 숫자는 25% 이하로 남으면 주황, 10% 이하면 빨강이 되고, 마지막 측정이 15분보다 오래되면 `~`가 붙습니다(`~61%`). 이때 값은 그사이 지난 재설정만 반영한 추정치입니다. 홈 목록이 바뀌면 `install.sh`가 플러그인도 다시 씁니다.

### 제거

```sh
./uninstall.sh
```

`launchd` 에이전트, 폴러가 쓰던 상태 파일, SwiftBar 플러그인을 제거합니다. 카드 파일(`runcat-usage.json`)은 그대로 남으니, 원하면 RunCat Neo 설정에서 소스를 직접 삭제하세요.

## 설정

환경 변수 (`install.sh`를 실행할 때 `RUNCAT_CLAUDE_HOMES` / `RUNCAT_CODEX_HOMES` / `RUNCAT_CLAUDE_REFRESH` / `RUNCAT_LANG`을 지정하면 `launchd` plist에 기록되고, 수동으로 실행할 때는 export):

| 변수 | 기본값 | 효과 |
|---|---|---|
| `RUNCAT_LANG` | 자동 (macOS 시스템 언어) | `ko` 또는 `en`으로 카드 언어 강제 지정 |
| `RUNCAT_CLAUDE_HOMES` | `~/.claude` | 조회할 Claude Code 설정 디렉터리 목록(쉼표 구분). 홈마다 카드가 하나씩 생김. `이름=경로`로 카드에 보일 이름 지정(`personal=~/.claude`) |
| `RUNCAT_CODEX_HOMES` | `~/.codex` | 조회할 Codex 홈 목록(쉼표 구분). 홈마다 카드가 하나씩 생김. `이름=경로`로 카드에 보일 이름 지정(`personal=~/.codex`) |
| `RUNCAT_CLAUDE_REFRESH` | 켜짐 | `0`이면 만료된 토큰을 갱신하려고 Claude Code를 띄우지 않음. 대신 카드가 Stale Reading을 표시 |
| `RUNCAT_POLL_INTERVAL` | `300` | 폴링 주기(초). 설치 시점에만 적용 |

카드 라벨과 플랜 이름은 `runcat_poll.py`(진입점 옆의 구현 파일) 상단에 있습니다:

- `STRINGS` — 언어별 표시 문자열 전체: `session` / `weekly` / `reset` 행 라벨, `left` 남은 비율 표현, 카운트다운 표현. 창(window) 식별자는 들어 있지 않으므로, 언어를 바꿔도 라벨만 바뀝니다
- `CODEX_PLAN_LABELS` — Codex `plan_type`을 표시명으로 매핑 (예: `prolite → "Pro 5x"`, `pro → "Pro 20x"`)
- Claude의 플랜(`Max 20x` 등)은 rate-limit 티어에서 자동으로 유도됩니다
- 모델별 주간 한도는 해당 모델 이름(예: `Fable`)을 그대로 사용하므로, 플랜이 스코프하는 모델이 바뀌면 자동으로 따라갑니다

## 인증과 안전성

- **Claude — 읽기 전용.** 액세스 토큰을 키체인에서, 또는 Claude Code가 자격증명을 파일에 두는 환경이라면 `~/.claude/.credentials.json`에서 *읽기만* 하고 **어느 쪽에도 절대 쓰지 않습니다.** 서명되지 않은 스크립트는 서명된 앱처럼 ACL을 보존하는 `SecItemUpdate`를 할 수 없고, 거친 `security -U` 쓰기는 Claude Code가 자기 자격증명에 접근하지 못하게 잠글 위험이 있습니다. 그래서 이 도구는 Claude 토큰을 직접 갱신하지 않습니다([ADR 0001](docs/adr/0001-claude-credentials-read-only.md)).
- **Claude — 만료된 토큰은 Claude Code가 갱신.** 토큰이 만료되면 폴러가 `claude --safe-mode`를 가상 터미널에서 몇 초 띄웁니다. 폴러 전용 빈 폴더(`~/.local/state/runcat-ai-usage/claude-probe`)에서 실행하고 `/status`만 입력합니다. Claude Code는 시작할 때마다 하듯 자기 토큰을 갱신하고, 폴러는 그 결과를 읽기만 합니다. safe mode라 훅·플러그인·MCP 서버·CLAUDE.md를 불러오지 않고, 프롬프트를 보내지 않으니 토큰도 쓰지 않습니다. Claude Code는 새 토큰이 읽힌 뒤에야(또는 40초 뒤에) 종료합니다. 홈마다 처음 한 번은 그 빈 폴더에 대한 폴더 신뢰 질문에 Yes로 답합니다. 홈마다 30분에 한 번까지만 시도하고, `RUNCAT_CLAUDE_REFRESH=0`으로 끌 수 있습니다([ADR 0002](docs/adr/0002-delegated-refresh.md)). 새 토큰을 받지 못하면 마지막 성공 폴링 때 저장해 둔 usage reading(`~/.claude/runcat-reading.json`)으로 카드를 다시 만듭니다(그사이 리셋 시각이 지난 창은 100% 남음으로 처리).
- **Codex — 파일 기반.** Codex 홈의 `auth.json`에 있는 토큰이 만료에 임박하면 표준 OAuth 엔드포인트로 갱신한 뒤 해당 파일에 되씁니다(Codex 자신이 쓰는 방식과 동일). Codex 토큰은 수명이 길어서 이 경우는 드뭅니다.
- 자격증명이나 토큰은 출력되거나 다른 곳에 저장되지 않으며, 해당 서비스의 usage 엔드포인트 외에는 어디로도 전송되지 않습니다.

## 주의사항

- 사용된 usage 엔드포인트는 **문서화되지 않은 내부 API**입니다(공식 클라이언트가 사용). 예고 없이 바뀔 수 있고, 그러면 이 도구와 `openusage` 모두 업데이트가 필요합니다.
- 값은 **이 맥의 토큰 기준**입니다. 다른 기기에서 쓴 사용량은 이 맥에서 다음 폴링이 성공할 때 반영됩니다.
- 리셋까지 남은 시간은 폴링마다 갱신되는 텍스트라(최대 `RUNCAT_POLL_INTERVAL`만큼 오래됨) 실시간 카운트다운이 아닙니다. RunCat 메뉴바는 한 줄만 지원하므로 두 퍼센트는 위아래가 아니라 가로로 나란히 표시됩니다(`55% · 55%`).

## 라이선스

[MIT](LICENSE)

---

*비공식 커뮤니티 통합입니다. "RunCat"은 해당 저작자의 상표이며, 이 프로젝트는 그들과 제휴하거나 승인받지 않았습니다.*
