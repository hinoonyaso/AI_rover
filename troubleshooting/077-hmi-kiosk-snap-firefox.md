# 077 HMI 키오스크(Firefox snap) 서비스가 바로 종료되거나 인증서 경고에서 멈춤

날짜: 2026-12-22 · 상태: 해결 · 관련: 체크리스트 20, `tools/ops/systemd/jetinspect-hmi-kiosk.service`

## 증상
1. `systemctl --user enable --now jetinspect-hmi-kiosk` 직후 `Main process exited, status=1/FAILURE`가 10초마다 반복됐다. Firefox 출력은 journal에 남지 않았다.
2. 1을 고친 뒤 Firefox 창 제목이 "Warning: Security Risk"였다. 대시보드 자체 서명 인증서를 `certutil -t P,,`로 프로필에 신뢰 등록한 뒤에도 같았다.
3. 원인을 찾으려고 `systemd-run --user`로 띄운 Firefox가 `timeout`이 끝난 뒤에도 남아 같은 프로필을 잡았다. 서비스의 Firefox는 "Close Firefox"(이미 실행 중) 창을 띄우고 종료했다.

## 원인
1. 서비스의 `NoNewPrivileges=true` 때문이다. `/usr/bin/firefox`는 snap이고, snap 앱은 setuid `snap-confine`을 거쳐 시작한다. 이 설정이 setuid를 막아 곧바로 종료됐다.
   - 확정 근거: 같은 사용자 서비스 환경(`systemd-run --user`)에서 그 줄만 없이 실행하면 Firefox가 떠 있었다. 그 줄을 지운 뒤 서비스가 재시작 없이 유지됐다.
2. 대시보드 인증서는 `CA:FALSE`인 자체 서명 인증서다. Firefox는 이런 인증서를 신뢰 목록(trust anchor)으로 받지 않는다.
   - 이 설명은 추정이다(Mozilla 정책에서 추론). 확인한 사실은 `P,,` 등록 뒤에도 경고가 그대로 남았다는 것뿐이다.
3. `systemd-run --wait`를 `timeout`으로 끊으면 클라이언트만 종료되고 transient 유닛(`run-uNNN.service`)은 계속 돈다.

## 해결
1. 서비스 파일에서 `NoNewPrivileges`를 뺐다. 이유는 서비스 파일 주석에 적었다.
2. 키오스크 프로필에 인증서 예외를 직접 넣었다. 브라우저에서 "위험을 감수하고 계속"을 눌렀을 때 생기는 기록과 같은 것이다.
   - 파일: `~/snap/firefox/common/hmi-profile/cert_override.txt`.
   - 내용: `172.30.1.82:8765:<TAB>OID.2.16.840.1.101.3.4.2.1<TAB><SHA-256 지문><TAB>`.
   - 그 뒤 창 제목이 "JetInspect-M 본체 화면"으로 바뀌었고, 화면 캡처에서 HMI가 그려진 것을 확인했다.
   - **인증서를 다시 만들거나 IP가 바뀌면 이 줄도 다시 써야 한다**(`tools/ops/README.md` 키오스크 절).
3. 남은 transient 유닛을 `systemctl --user stop run-u314.service`로 멈췄다.

## 재발 방지
- snap 앱을 띄우는 사용자 서비스에는 `NoNewPrivileges`를 넣지 않는다.
- snap Firefox 프로필은 홈의 숨김 폴더(`~/.local`)가 아닌 `~/snap/firefox/common/` 아래에 둔다.
- `systemd-run --user`로 시험한 뒤에는 `systemctl --user list-units 'run-u*'`로 남은 유닛이 없는지 확인한다.
