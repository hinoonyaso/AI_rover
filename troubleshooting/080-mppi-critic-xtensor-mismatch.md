# 080 MPPI controller_server가 첫 목표에서 segfault (LateralRatioCritic xtensor 불일치)

- 날짜: 2026-12-22
- 관련: `src/jetrover_nav_plugins`(LateralRatioCritic, 8.13.18), `prd/offline-remaining-plan-20261222.md` S
- 상태: 해결

## 증상
호스트 Gazebo에서 DWB/MPPI 비교 큐를 돌렸다(`CTRL=mppi`, `nav2_params_mppi.yaml`). 첫 목표를 받자마자 `controller_server`가 exit code −11(segfault)로 죽었다. lifecycle 관리자가 Nav2를 내려서 이후 목표 29개가 모두 `rejected`였다.

함께 발견한 것: 호스트의 MPPI 변형 파일이 오래된 상태였다. 변형은 git이 추적하지 않는 생성 파일(`tools/nav/ab_params/.gitignore`)이라 호스트에는 11-22에 만든 `nav2_params_mppi.yaml`만 있었다. `_nolr` 파일은 아예 없어서 `mppi_nolr` 단계는 Nav2가 뜨지 못했다. 따라서 "LateralRatioCritic을 끄면 죽지 않는다"는 대조는 이번에 얻지 못했다. → `sim_avoid_run.sh`가 MPPI 변형을 쓸 때마다 `make_variants.sh`로 다시 만든다.

## 원인
- 설치된 `nav2_mppi_controller`는 `XTENSOR_USE_XSIMD`로 빌드돼 있다. 그래서 `xt::xtensor<float, 1>`이 `uvector<float, xsimd::aligned_allocator<float, N>>`이다. N은 Jetson(arm64)에서 16, 호스트(amd64, AVX 빌드)에서 32다. `nm -DC libmppi_critics.so`로 확인했다.
- 우리 플러그인은 xsimd 없이 빌드됐다. 그래서 같은 이름의 `xt::xtensor<float, 1>`이 `std::allocator`를 쓰는 다른 자료형이 됐다.
- `CriticData`(costs, state.vx/vy)를 참조로 주고받으므로, 메모리 배치가 다르면 정의되지 않은 동작이다.
  - 호스트(정렬 32)에서는 바로 죽었다.
  - Jetson(정렬 16)에서는 arm64 malloc 정렬이 우연히 같아 10월 실기 시험이 돌았던 것으로 본다(**추정**).

## 해결
`src/jetrover_nav_plugins/CMakeLists.txt`가 설치된 `libmppi_critics.so`의 심볼에서 정렬 N을 읽는다. 그리고 `XTENSOR_USE_XSIMD XTENSOR_DEFAULT_ALIGNMENT=N`으로 빌드한다. 값을 못 읽으면 경고를 낸다.

## 확인
- Jetson: 빌드 시 "alignment 16"을 읽었다. 플러그인 심볼이 `xsimd::aligned_allocator<float, 16>`으로 바뀌었다. `colcon test` 22개 중 실패 0이다.
- 호스트: 재빌드 때 "alignment 32"를 읽었다. 플러그인 심볼이 `aligned_allocator<float, 32>`로 바뀌었다. MPPI 30구간에서 segfault 0, 28/30 성공(실패 2는 S4 시간 초과, `docs/benchmarks/navigation/dwb_vs_mppi_sim_20261222.md`).

## 재발 방지
- Nav2 플러그인을 xtensor로 만들 때는 Nav2와 같은 xtensor 매크로로 빌드한다. 확인 방법: `nm -DC <플러그인>.so | grep -o 'uvector<float, [^>]*>'` 결과가 `libmppi_critics.so`와 같아야 한다.
