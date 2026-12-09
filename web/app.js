"use strict";

const $ = (selector, parent = document) => parent.querySelector(selector);
const pageNode = $("#page");
const dialog = $("#dialog");
const labels = {
  dashboard: "대시보드", stock: "주식 자동화", youtube: "유튜브 스튜디오",
  activity: "실행 기록", settings: "설정",
};
const statusLabels = {
  draft: "초안 준비", rendering: "영상 생성 중", ready: "영상 완료",
  uploading: "업로드 중", uploaded: "비공개 업로드", scheduled: "공개 예약 완료",
};
const shortTopics = {game: "게임", meme: "밈", trend: "트렌드"};
const kisModes = {paper: "KIS 모의 계좌", real: "KIS 실계좌"};
const kisOrderStatuses = {sending: "전송 중", pending: "접수", filled: "체결", cancelled: "취소",
  expired: "만료", rejected: "거절", uncertain: "접수 확인 필요", not_placed: "접수 없음"};
const formats = {short: "쇼츠 · 9:16", wide: "자막 영상 · 16:9"};
const topicImages = {
  "직장인을 위한 ETF 입문": "market", "한 달 가계부, 3분으로 시작하기": "desk",
  "하루를 정리하는 생산성 루틴": "studio",
};
const clock = new Intl.DateTimeFormat("ko-KR", {timeZone: "Asia/Seoul", hour: "2-digit", minute: "2-digit", hourCycle: "h23"});
const clockSeconds = new Intl.DateTimeFormat("ko-KR", {timeZone: "Asia/Seoul", hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23"});
const shortDate = new Intl.DateTimeFormat("ko-KR", {timeZone: "Asia/Seoul", month: "numeric", day: "numeric"});
const dayDate = new Intl.DateTimeFormat("ko-KR", {timeZone: "Asia/Seoul", year: "numeric", month: "long", day: "numeric", weekday: "short"});
const numbers = new Intl.NumberFormat("ko-KR", {maximumFractionDigits: 0});
let state = null;
let range = 30;
let chartObserver;
let selectedVideo;
let toastTimer;
let refreshing = false;
let readActivity = null;
let desktopUpdate = null;

function escapeText(value) {
  return String(value ?? "").replace(/[&<>"']/g, (match) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[match]));
}

function icon(name) {
  return `<i class="ri-${name}" aria-hidden="true"></i>`;
}

function colorIcon(name, color) {
  return `<span class="color-icon ${color}">${icon(name)}</span>`;
}

function pageName() {
  const name = window.location.hash.slice(1);
  return Object.hasOwn(labels, name) ? name : "dashboard";
}

function money(amount) {
  return "₩" + numbers.format(amount);
}

function percent(amount) {
  return `${amount > 0 ? "+" : ""}${amount.toFixed(2)}%`;
}

function panelHead(title, description = "", action = "") {
  return `<div class="panel-head"><div><h2>${title}</h2>${description ? `<p>${description}</p>` : ""}</div>${action}</div>`;
}

function heading(title, description, actions = "") {
  return `<div class="page-head"><div><h1>${title}</h1><p>${description}</p></div><div class="heading-actions">${actions}</div></div>`;
}

function dateLabel() {
  return `<span class="date-label">${icon("calendar-2-line")}${dayDate.format(new Date(state.serverTime))}</span>`;
}

function button(label, image, action, classes = "", extra = "") {
  return `<button type="button" class="button ${classes}" data-action="${action}" ${extra}>${image ? icon(image) : ""}${label}</button>`;
}

function pill(label, style, dot = false) {
  return `<span class="pill ${style}">${dot ? '<span class="dot"></span>' : ""}${label}</span>`;
}

function stat(label, image, color, value, foot, style = "") {
  return `<article class="panel stat"><div class="stat-top">${colorIcon(image, color)}${label}</div>
      <div class="stat-number ${style}">${value}</div><div class="stat-foot">${foot}</div></article>`;
}

function inRange(history) {
  const last = Date.parse(history.at(-1).date);
  const limit = last - (range - 1) * 86_400_000;
  return history.filter((point) => Date.parse(point.date) >= limit);
}

function chartPanel(standard = false) {
  const portfolio = state.portfolio;
  const data = inRange(portfolio.history);
  const delta = 100 * (data.at(-1).value / data[0].value - 1);
  const choices = [7, 30, 90].map((days) => `<button type="button" data-action="range" data-days="${days}" aria-pressed="${range === days}">${days}일</button>`).join("");
  const switcher = `<div class="range-switch" role="group" aria-label="차트 기간">${choices}</div>`;
  return `<article class="panel chart-panel ${standard ? "standard-panel" : ""}">
    ${panelHead("포트폴리오 추이", "모의 투자 자산의 일별 변화", switcher)}
    <div class="chart-summary"><strong>${money(portfolio.value)}</strong>
    <span class="gain ${delta < 0 ? "negative" : ""}" aria-label="선택 기간 수익률">${percent(delta)}</span></div>
    <div class="chart-plot"><canvas tabindex="0" role="img" aria-label="최근 ${range}일 모의 자산 추이. 좌우 방향키로 값을 확인할 수 있습니다."></canvas><div class="chart-tooltip" aria-live="polite" hidden></div></div>
    <div class="chart-footer"><span><i class="chart-line"></i>모의 자산</span><span>시작 자산 <b>${money(portfolio.capital)}</b></span></div>
  </article>`;
}

function automationItem(label, kind, image, color) {
  const enabled = state.settings[kind + "Enabled"];
  return `<div class="automation-item">${colorIcon(image, color)}
    <div><h3>${label}</h3><p>${icon("time-line")} ${enabled ? "매일 " + state.settings[kind + "Time"] : "일시 정지"}</p></div>
    ${enabled ? pill("예약됨", "active", true) : pill("꺼짐", "neutral")}</div>`;
}

function automationPanel() {
  const today = state.serverTime.slice(0, 10);
  const next = ["stock", "youtube"].filter((kind) => state.settings[kind + "Enabled"]).map((kind) => {
    const time = state.settings[kind + "Time"];
    const tomorrow = state.lastScheduled[kind] === today;
    return {label: kind === "stock" ? "주식 모의매매" : "유튜브 콘텐츠", time, tomorrow};
  }).sort((a, b) => Number(a.tomorrow) - Number(b.tomorrow) || a.time.localeCompare(b.time))[0];
  const schedule = next ? `<span>${next.label}</span><strong>${next.tomorrow ? "내일" : "오늘"} ${next.time}</strong>` :
    '<span>예약된 작업 없음</span>';
  return `<section class="panel automation-panel">
    ${panelHead("자동화 현황", "작업별 실행 상태와 예약 시간", `<a href="#settings" class="icon-button" aria-label="자동화 설정">${icon("settings-3-line")}</a>`)}
    ${automationItem("주식 모의매매", "stock", "line-chart-line", "green")}
    ${automationItem("유튜브 콘텐츠", "youtube", "youtube-line", "peach")}
    <div class="upcoming"><span class="upcoming-label">${icon("calendar-2-line")} 다음 예약</span><div>${schedule}</div></div>
    <div class="automation-footer"><span>${icon("time-line")} 한국 표준시</span><a href="#settings" class="text-link">예약 관리 ${icon("arrow-right-line")}</a></div>
  </section>`;
}

function pipeline(videos, full = false) {
  const rows = videos.map((video) => {
    const image = Object.hasOwn(topicImages, video.topic) ? topicImages[video.topic] : "studio";
    return `<tr><td><button type="button" class="video-name" data-action="video" data-id="${video.id}">
        <img class="video-thumb thumb-${image}" src="/assets/${image}.jpg" alt="" width="53" height="32">
        <span>${escapeText(video.title)}</span></button></td>
      <td>${formats[video.format]}</td><td>${pill(statusLabels[video.status], video.status)}</td>
      <td><time datetime="${video.created}">${shortDate.format(new Date(video.created))} ${clock.format(new Date(video.created))}</time></td>
      <td><button type="button" class="icon-button video-action" aria-label="${escapeText(video.title)} 상세 보기" data-action="video" data-id="${video.id}">${icon("arrow-right-s-line")}</button></td></tr>`;
  }).join("");
  const action = full ? "" : `<a href="#youtube" class="button ghost sm">스튜디오 열기 ${icon("arrow-right-up-line")}</a>`;
  return `<section class="panel pipeline-panel">
    ${panelHead("유튜브 제작 대기열", "초안과 영상의 진행 상태를 확인하세요.", action)}
    ${rows ? `<div class="table-wrap"><table class="queue-table"><thead><tr><th scope="col">콘텐츠</th><th scope="col">형식</th><th scope="col">상태</th><th scope="col">생성 시간</th><th scope="col">보기</th></tr></thead>
    <tbody>${rows}</tbody></table></div>` : '<p class="empty">아직 제작 중인 콘텐츠가 없습니다.</p>'}
  </section>`;
}

function dashboard() {
  const portfolio = state.portfolio;
  const drafts = state.videos.filter((video) => video.status === "draft").length;
  const completed = state.activity.filter((entry) => entry.status === "success").length;
  const recent = state.activity[0] ? clock.format(new Date(state.activity[0].at)) : "기록 없음";
  const totalClass = portfolio.return < 0 ? "negative" : "positive";
  const stats = [
    stat("모의 포트폴리오", "wallet-3-line", "green", money(portfolio.value), portfolio.symbol === "DEMO" ? "샘플 데이터 · 원화" : `${escapeText(portfolio.symbol)} · 원화`),
    stat("누적 수익률", "line-chart-line", "blue", percent(portfolio.return), "시작 자산 대비", totalClass),
    stat("영상 초안", "vidicon-line", "peach", `${drafts}<sub>개</sub>`, `전체 콘텐츠 ${state.videos.length}개`),
    stat("최근 완료 작업", "flashlight-line", "purple", `${completed}<sub>회</sub>`, `최근 실행 ${recent}`),
  ].join("");
  return `${heading("자동화 대시보드", "주식 전략과 유튜브 콘텐츠 제작을 한 곳에서 운영하세요.",
    dateLabel() + button("지금 실행", "play-mini-fill", "run", "primary", 'data-kind="all"'))}
    <section class="stats-grid" aria-label="주요 지표">${stats}</section>
    <div class="main-grid">${chartPanel()}${automationPanel()}</div>
    ${pipeline(state.videos.slice(0, 3))}`;
}

function stockPage() {
  const portfolio = state.portfolio;
  const source = portfolio.symbol === "DEMO" ? "DEMO · 샘플 종가" : escapeText(portfolio.symbol) + " · 사용자 CSV";
  const options = state.datasets.map(({symbol}) => `<option value="${escapeText(symbol)}"${symbol === portfolio.symbol ? " selected" : ""}>${escapeText(symbol === "DEMO" ? "DEMO (샘플)" : symbol)}</option>`).join("");
  const trades = portfolio.trades.slice(-20).reverse().map((trade) => `<tr><td>${trade.date}</td>
    <td>${pill(trade.side === "buy" ? "모의 매수" : "모의 매도", trade.side === "buy" ? "active" : "neutral")}</td>
    <td>${numbers.format(trade.shares)}주</td><td>${money(trade.price)}</td></tr>`).join("");
  return `${heading("주식 자동화", "KIS 국내주식 자동매매와 종가 기반 모의 전략을 관리하세요.",
    button("종가 가져오기", "file-upload-line", "import", "ghost") +
    button("모의 실행", "play-mini-fill", "run", "primary", 'data-kind="stock"'))}
    ${brokerPanel()}
    <div class="detail-grid">
      <div class="stack">${chartPanel(true)}
        <section class="panel standard-panel">${panelHead("모의 거래 내역", "종가에서 가상으로 체결된 최근 거래")}
          ${trades ? `<div class="table-wrap"><table class="queue-table"><thead><tr><th>날짜</th><th>거래</th><th>수량</th><th>종가</th></tr></thead><tbody>${trades}</tbody></table></div>` : '<p class="empty">현재 설정으로 체결된 모의 거래가 없습니다.</p>'}
        </section>
      </div>
      <div class="stack">
        <section class="panel standard-panel">${panelHead("전략 설정", "단기·장기 이동평균과 투자 비중을 설정하세요.")}
          <form class="form" data-form="strategy">
            <div class="field"><label for="symbol">가격 데이터</label><select id="symbol" name="symbol">${options}</select></div>
            <div class="field"><label for="capital">시작 자산 (원)</label><input id="capital" name="capital" type="number" value="${state.settings.capital}" min="1000" max="1000000000000" required></div>
            <div class="field-grid">
              <div class="field"><label for="shortWindow">단기 평균 (거래일)</label><input id="shortWindow" name="shortWindow" type="number" value="${state.settings.shortWindow}" min="2" max="60" required></div>
              <div class="field"><label for="longWindow">장기 평균 (거래일)</label><input id="longWindow" name="longWindow" type="number" value="${state.settings.longWindow}" min="3" max="250" required></div>
            </div>
            <div class="field"><label for="allocation">매수 비중 (%)</label><input id="allocation" name="allocation" type="number" value="${state.settings.allocation}" min="1" max="100" required></div>
            <div class="form-footer"><button class="button primary" type="submit">저장하고 계산</button></div>
            <span class="form-error" role="alert" hidden></span>
          </form>
        </section>
        <section class="panel standard-panel">${panelHead("데이터와 보유 현황")}
          <div class="status-row"><span>사용 데이터</span><strong>${source}</strong></div>
          <div class="status-row"><span>마지막 종가</span><strong>${portfolio.lastClose}</strong></div>
          <div class="status-row"><span>보유 수량</span><strong>${numbers.format(portfolio.shares)}주</strong></div>
          <div class="status-row"><span>모의 현금</span><strong>${money(portfolio.cash)}</strong></div>
          <div class="info-box">${icon("information-line")} <span>수수료와 세금 없이 계산한 모의 결과입니다. 실제 증권 계좌에는 주문이 전송되지 않습니다.</span></div>
        </section>
      </div>
    </div>`;
}

function kisModeOptions(selected) {
  return Object.entries(kisModes).map(([value, label]) =>
    `<option value="${value}"${selected === value ? " selected" : ""}>${label}</option>`).join("");
}

function brokerMarket() {
  const {market, owns, orders, mode, symbol} = state.broker;
  const prices = {idle: "시세 대기", closed: "정규장 거래 대기", stale: "최근 체결 대기", live: "최근 체결", error: "시세 조회 오류"};
  const items = orders.filter((order) => order.mode === mode).slice(0, 6);
  return `<div class="live-readout">
      <div><span>${escapeText(symbol || "종목 미선택")}</span><strong>${market.price ? money(market.price) : "—"}</strong></div>
      <div>${pill(prices[market.status], market.status === "live" ? "active" : "neutral", market.status === "live")}
      ${market.at ? `<span>${clockSeconds.format(new Date(market.at))} KST</span>` : ""}<span>전략 보유 ${numbers.format(owns)}주</span></div>
    </div>
    ${market.error ? `<p class="form-error">${escapeText(market.error)}</p>` : ""}
    ${items.length ? `<ul class="activity-list kis-orders">${items.map((order) => `<li>
      <div><strong>${escapeText(order.symbol)} · ${order.side === "buy" ? "매수" : "매도"} ${order.quantity}주 · ${money(order.price)}</strong>
      <time>${shortDate.format(new Date(order.created))} ${clock.format(new Date(order.created))} · 체결 ${order.filled}주</time>
      ${order.error ? `<span class="form-error">${escapeText(order.error)}</span>` : ""}</div>
      ${pill(kisOrderStatuses[order.status], order.status === "uncertain" || order.status === "rejected" ? "error" : "neutral")}</li>`).join("")}</ul>` : ""}`;
}

function brokerControls() {
  const {mode, profiles, enabled, symbol, maxOrderKrw, hasUncertain} = state.broker;
  const profile = profiles[mode];
  return `<div class="status-row"><span>${kisModes[mode]}${profile ? ` · 끝자리 ${escapeText(profile)}` : " · 연결 대기"}</span>
     ${pill(enabled ? "자동매매 작동 중" : "자동매매 중지", enabled ? "active" : "neutral", enabled)}</div>
    ${hasUncertain ? button("미확인 주문 확인", "information-line", "kis-resolve", "ghost") :
      enabled ? button("신규 주문 중지", "pause-circle-line", "kis-stop", "ghost") :
      button("자동매매 시작", "play-mini-fill", "kis-start", "primary", profile && symbol && maxOrderKrw ? "" : "disabled")}`;
}

function brokerPanel() {
  const {mode, symbol, maxOrderKrw, shortWindow, longWindow, enabled} = state.broker;
  const locked = enabled ? "disabled" : "";
  return `<section class="panel standard-panel integration-panel">
    ${panelHead("KIS 실시간 시세와 자동매매", "한국투자증권 · 국내주식 KRX",
      state.localIntegrations ? button("계좌 연결", "links-line", "kis-connect", "ghost sm") : "")}
    ${state.localIntegrations ? `<div class="settings-grid">
      <div><div id="kis-market">${brokerMarket()}</div><div id="kis-controls">${brokerControls()}</div></div>
      <form class="form" data-form="kis-settings">
        <div class="field-grid">
          <div class="field"><label for="kis-mode">사용 계좌</label><select id="kis-mode" name="mode" ${locked}>${kisModeOptions(mode)}</select></div>
          <div class="field"><label for="kis-symbol">종목 코드</label><input id="kis-symbol" name="symbol" value="${escapeText(symbol)}" pattern="[0-9A-Za-z]{6}" maxlength="6" placeholder="6자리" required ${locked}></div>
        </div>
        <div class="field"><label for="kis-max">한 주문 최대 금액 (원)</label><input id="kis-max" name="max" type="number" min="1" max="1000000000000" value="${maxOrderKrw || ""}" required ${locked}></div>
        <div class="field-grid">
          <div class="field"><label for="kis-short">단기 평균 (분)</label><input id="kis-short" name="short" type="number" min="2" max="28" value="${shortWindow}" required ${locked}></div>
          <div class="field"><label for="kis-long">장기 평균 (분)</label><input id="kis-long" name="long" type="number" min="3" max="29" value="${longWindow}" required ${locked}></div>
        </div>
        <small class="data-description">정규장 연속 거래 시간에 최신 체결가를 5초 간격으로 조회합니다. 확정된 분봉의 이동평균으로 지정가 주문을 판단합니다.</small>
        <div class="form-footer"><button type="submit" class="button ghost" ${locked}>자동매매 설정 저장</button></div>
        <span class="form-error" role="alert" hidden></span>
      </form>
    </div>` : '<p class="data-description">계좌 연결은 설치된 FlowDesk 앱에서 사용할 수 있습니다.</p>'}
  </section>`;
}

function channelPanel() {
  const {channel, pending, error} = state.youtubeConnection;
  const actions = state.localIntegrations ? button(channel ? "채널 변경" : "채널 연결", "links-line", "youtube-connect", "ghost sm") : "";
  return `${panelHead("YouTube 채널", "채널을 연결하면 비공개 업로드와 예약 공개를 사용할 수 있습니다.", actions)}
    ${channel ? `<div class="status-row"><div><strong>${escapeText(channel.title)}</strong> ${escapeText(channel.handle)}</div>${pill("연결됨", "active", true)}</div>
       <div class="quick-actions">
       ${button("연결 해제", "", "youtube-disconnect", "ghost sm")}</div>` :
       `<p class="data-description">${pending ? "Google 인증 대기 중" : state.localIntegrations ? "연결된 채널이 없습니다." : "채널 연결은 설치된 FlowDesk 앱에서 사용할 수 있습니다."}</p>`}
    ${error ? `<p class="form-error">${escapeText(error)}</p>` : ""}`;
}

function trendReport(category, group) {
  const checked = new Date(group.checkedAt);
  const common = group.terms.map(({term}) => escapeText(term)).join(" · ");
  const examples = group.examples.map((item) => `<li><a class="short-source-link" href="https://www.youtube.com/shorts/${escapeText(item.videoId)}" target="_blank" rel="noopener noreferrer">${escapeText(item.title)}</a>
    <span>${escapeText(item.channel)} · ${numbers.format(item.views)}회${item.duration ? ` · ${item.duration}초` : ""}</span></li>`).join("");
  return `<details class="trend-report">
    <summary><strong>${escapeText(shortTopics[category])}</strong> <span>${group.sampleSize}편 · ${group.channelCount}개 채널</span>
      ${group.styleLabel ? `<span>${escapeText(group.styleLabel)}</span>` : ""}</summary>
    <p class="data-description">${shortDate.format(checked)} ${clock.format(checked)} KST 기준 · 검색 조건을 통과한 ${group.candidateCount}편 중 조회수 1만 회 이상 ${group.popularCount}편</p>
    ${group.sampleSize ? `<p>${group.styleLabel ? `표본 ${group.sampleSize}편 중 ${group.styleCount}편에서 ${escapeText(group.styleLabel)} 제목이 보였습니다.` : "첫 장면은 각 소재의 제목 구성을 참고합니다."}
      ${group.medianSeconds ? `영상 길이 중앙값은 ${group.medianSeconds}초입니다.` : ""}</p>` : ""}
    ${common ? `<p>여러 채널에 등장한 소재 · ${common}</p>` : ""}
    ${group.paletteLabel ? `<p>표지 ${group.coverCount}장 중 다수가 ${escapeText(group.paletteLabel)}을 사용했습니다.</p>` : ""}
    ${examples ? `<ul class="trend-examples">${examples}</ul>` : ""}
  </details>`;
}

function shortsFeedback() {
  const shorts = state.shorts;
  const reports = Object.entries(shorts.reports || {});
  return `<div class="status-row shorts-count"><span>오늘 공개 예약 <strong>${shorts.scheduledToday}/2편</strong></span>
      ${shorts.pendingToday ? `<span>준비 중 ${shorts.pendingToday}편</span>` : ""}</div>
    ${shorts.message ? `<p class="data-description" role="status">${escapeText(shorts.message)}</p>` : ""}
    ${shorts.error ? `<p class="form-error" role="alert">${escapeText(shorts.error)}</p>` : ""}
    ${reports.length ? `<h3 class="trend-heading">최근 인기 쇼츠 분석</h3>${reports.map(([category, group]) => trendReport(category, group)).join("")}` : ""}`;
}

function shortsPanel() {
  if (!state.shorts) return "";
  const shorts = state.shorts;
  const channel = state.youtubeConnection.channel;
  const shortcuts = ["인기 쇼츠 분석", "게임 쇼츠 만들기", "밈 쇼츠 만들기", "쇼츠 두 편 만들기", "오늘 두 편 예약", "자동화 일시정지"];
  return `<section class="panel standard-panel shorts-panel">
    ${panelHead("쇼츠 자동화", "최근 7일 밈·게임·트렌드 쇼츠에서 반복되는 소재와 구성을 찾아 제작합니다. 정치·종교·도박 등은 제외합니다.",
      pill(shorts.enabled ? "자동 예약 켜짐" : "자동 예약 꺼짐", shorts.enabled ? "active" : "neutral", shorts.enabled))}
    ${state.localIntegrations && channel ? `<div class="shorts-grid">
      <form class="form shorts-config" data-form="shorts-settings">
        <label class="toggle-control" for="shorts-enabled">하루 쇼츠 두 편 자동 예약
          <input id="shorts-enabled" name="enabled" type="checkbox" ${shorts.enabled ? "checked" : ""}></label>
        <div class="field-grid">
          <div class="field"><label for="shorts-time-first">첫 공개 시간</label><input id="shorts-time-first" name="first" type="time" value="${shorts.times[0]}" required></div>
          <div class="field"><label for="shorts-time-second">두 번째 공개 시간</label><input id="shorts-time-second" name="second" type="time" value="${shorts.times[1]}" required></div>
        </div>
        <div class="field"><label for="shorts-kids">쇼츠의 아동용 콘텐츠 여부</label><select id="shorts-kids" name="kids">
          <option value="">선택해 주세요</option><option value="no" ${shorts.madeForKids === false ? "selected" : ""}>아니요</option>
          <option value="yes" ${shorts.madeForKids === true ? "selected" : ""}>예</option>
        </select></div>
        <p class="shorts-hint">한국 표준시 · ${escapeText(channel.title)}<br>다음 24시간의 공개를 준비하며, 놓친 슬롯은 당일 남은 시간에 배정합니다.</p>
        <div class="form-footer"><button class="button primary" type="submit">자동 예약 설정 저장</button></div>
        <span class="form-error" role="alert" hidden></span>
      </form>
      <div class="shorts-command">
        <form class="form" data-form="shorts-command">
          <div class="field"><label for="shorts-command">쇼츠 명령창</label><div class="command-entry">
            <input id="shorts-command" name="command" type="text" maxlength="120" placeholder="예: 게임 쇼츠 만들기" required>
            <button class="button primary" type="submit">실행</button>
          </div></div>
          <div class="shorts-shortcuts">${shortcuts.map((command) => button(command, "", "shorts-shortcut", "ghost sm", `data-command="${escapeText(command)}"`)).join("")}</div>
          <span class="form-error" role="alert" hidden></span>
        </form>
        <div id="shorts-feedback">${shortsFeedback()}</div>
      </div>
    </div>` : `<p class="data-description">${state.localIntegrations ? "채널을 연결하면 소재 검색과 명령창을 사용할 수 있습니다." : "설치된 FlowDesk 앱에서 YouTube 채널을 연결해 사용하세요."}</p>
      ${state.localIntegrations ? button("채널 연결", "links-line", "youtube-connect", "primary sm") : ""}`}
  </section>`;
}

function youtubePage() {
  return `${heading("유튜브 스튜디오", "쇼츠를 제작하고 연결된 채널에서 공개를 예약하세요.",
    button("직접 초안 만들기", "add-line", "new-video", "ghost"))}
    <div class="stack">
      ${shortsPanel()}
      ${pipeline(state.videos, true)}
      <section class="panel standard-panel" id="youtube-channel">${channelPanel()}</section>
    </div>`;
}

function activityList(entries, limit = entries.length) {
  if (!entries.length) return '<p class="empty">아직 실행 기록이 없습니다.</p>';
  return `<ul class="activity-list">${entries.slice(0, limit).map((entry) => `<li>
    ${colorIcon(entry.kind === "stock" ? "line-chart-line" : "youtube-line", entry.kind === "stock" ? "green" : "peach")}
    <div><strong>${escapeText(entry.title)}</strong><time datetime="${entry.at}">${shortDate.format(new Date(entry.at))} ${clock.format(new Date(entry.at))}</time></div>
    ${entry.status === "error" ? pill("실패", "error") : pill("완료", "success")}
  </li>`).join("")}</ul>`;
}

function activityPage() {
  return `${heading("실행 기록", "모의 계산, 초안 생성과 영상 제작 결과를 확인하세요.", dateLabel())}
    <section class="panel standard-panel">${panelHead("최근 작업")}${activityList(state.activity)}</section>`;
}

function formatOptions(selected) {
  return Object.entries(formats).map(([value, label]) => `<option value="${value}"${value === selected ? " selected" : ""}>${label}</option>`).join("");
}

function settingsPage() {
  const settings = state.settings;
  const channel = state.youtubeConnection.channel;
  return `${heading("설정", "매일 실행할 작업과 유튜브 제작 기본값을 설정하세요.")}
    <form class="form" data-form="settings">
      <div class="settings-grid">
        <section class="panel standard-panel">${panelHead("주식 모의매매 예약", "선택한 가격 데이터로 전략을 다시 계산합니다.")}
          <div class="form">
            <label class="toggle-control" for="stockEnabled">매일 모의매매 실행 <input id="stockEnabled" name="stockEnabled" type="checkbox" ${settings.stockEnabled ? "checked" : ""}></label>
            <div class="field"><label for="stockTime">실행 시간 (한국 표준시)</label><input id="stockTime" name="stockTime" type="time" value="${settings.stockTime}" required></div>
          </div>
        </section>
        <section class="panel standard-panel">${panelHead("유튜브 제작 예약", state.shorts?.enabled ? "유튜브 스튜디오에서 하루 두 편 자동 예약을 관리하세요." : "저장한 주제로 매일 새 콘텐츠 초안을 만듭니다.")}
          <details class="legacy-schedule" ${state.shorts?.enabled ? "" : "open"}>
          <summary>주제 목록 예약</summary><div class="form">
            <label class="toggle-control" for="youtubeEnabled">매일 초안 생성 <input id="youtubeEnabled" name="youtubeEnabled" type="checkbox" ${settings.youtubeEnabled ? "checked" : ""}></label>
            <div class="field"><label for="youtubeTime">실행 시간 (한국 표준시)</label><input id="youtubeTime" name="youtubeTime" type="time" value="${settings.youtubeTime}" required></div>
            <div class="field"><label for="defaultTopic">예약 주제</label><input id="defaultTopic" name="defaultTopic" type="text" value="${escapeText(settings.defaultTopic)}" maxlength="65" required></div>
            <div class="field"><label for="defaultFormat">영상 형식</label><select id="defaultFormat" name="defaultFormat">${formatOptions(settings.defaultFormat)}</select></div>
            <label class="toggle-control" for="autoRender">초안 생성 후 MP4 만들기 <input id="autoRender" name="autoRender" type="checkbox" ${settings.autoRender ? "checked" : ""}></label>
            ${state.localIntegrations ? `<label class="toggle-control" for="autoUpload">완성된 영상을 자동으로 공개 예약 <input id="autoUpload" name="autoUpload" type="checkbox" ${settings.autoUpload ? "checked" : ""} ${channel && !state.shorts?.enabled ? "" : "disabled"}></label>
              ${channel ? `<small>게시 채널 · ${escapeText(channel.title)}</small>` : '<a class="text-link" href="#youtube">YouTube 채널 연결</a>'}
              <div class="field"><label for="publishTime">공개 시간 (한국 표준시)</label><input id="publishTime" name="publishTime" type="time" value="${settings.publishTime}" required></div>
              <div class="field"><label for="youtubeKids">예약 영상의 아동용 콘텐츠 여부</label><select id="youtubeKids" name="youtubeKids">
                <option value="">선택해 주세요</option><option value="no" ${settings.youtubeKids === false ? "selected" : ""}>아니요</option><option value="yes" ${settings.youtubeKids === true ? "selected" : ""}>예</option>
              </select></div>
              <div class="field"><label for="youtubeQueue">자동 게시할 주제 목록</label><textarea id="youtubeQueue" name="youtubeQueue" rows="3" maxlength="5950" placeholder="새 주제를 한 줄에 하나씩 입력하세요.">${escapeText(settings.youtubeQueue.join("\n"))}</textarea>
              <small>예약 시간이 되면 첫 주제를 제작합니다. YouTube에 예약한 영상은 앱을 닫아도 지정한 시간에 공개됩니다.</small></div>` : ""}
          </div></details>
        </section>
      </div>
      <div class="info-box">${icon("information-line")} <span>예약은 서버가 실행 중일 때 한국 표준시 기준 하루 한 번 작동합니다. 같은 날 재시작하면 지나간 예약을 처리합니다.</span></div>
      <div class="form-footer"><button class="button primary" type="submit">설정 저장</button></div>
      <span class="form-error" role="alert" hidden></span>
    </form>${window.flowdeskDesktop ? '<section class="panel standard-panel desktop-update" id="desktop-update"></section>' : ""}`;
}

function renderUpdate() {
  const panel = $("#desktop-update");
  if (!panel) return;
  const { version, status, available, percent } = desktopUpdate || {};
  const labels = {
    idle: "앱을 시작할 때와 실행 중에 새 버전을 자동으로 확인합니다.",
    checking: "GitHub Releases에서 새 버전을 확인하고 있습니다.",
    current: "최신 버전을 사용하고 있습니다.",
    downloading: `새 버전 ${escapeText(available)} 다운로드 중 · ${Number(percent) || 0}%`,
    ready: `새 버전 ${escapeText(available)} 다운로드가 끝났습니다. 앱을 닫으면 설치됩니다.`,
    restarting: "업데이트를 설치하고 앱을 다시 시작합니다.",
    error: "업데이트를 확인하거나 다운로드하지 못했습니다. 잠시 후 다시 시도해 주세요.",
    unavailable: "업데이트는 Windows 설치 버전에서 사용할 수 있습니다.",
  };
  const action = status === "ready" ? button("재시작 후 설치", "refresh-line", "install-update", "primary sm")
    : status && status !== "unavailable" ? button("업데이트 확인", "refresh-line", "check-update", "ghost sm",
      ["checking", "downloading", "restarting"].includes(status) ? "disabled" : "") : "";
  panel.innerHTML = panelHead("프로그램 업데이트", version ? `현재 버전 ${escapeText(version)}` : "", action)
    + `<p class="data-description" role="status">${labels[status] || "버전을 확인하고 있습니다."}</p>`;
}

function updateChanged(update) {
  if (!update) return;
  const showNotice = desktopUpdate && desktopUpdate.status !== "ready" && update.status === "ready";
  desktopUpdate = update;
  renderUpdate();
  if (showNotice) toast("새 버전을 받았습니다. 앱을 닫으면 설치됩니다.");
}

const pages = {dashboard, stock: stockPage, youtube: youtubePage, activity: activityPage, settings: settingsPage};

function renderPage() {
  if (!state) return;
  const name = pageName();
  $("#breadcrumb").textContent = labels[name];
  document.title = `${labels[name]} · FlowDesk`;
  for (const link of document.querySelectorAll("[data-page]")) {
    if (link.dataset.page === name) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  chartObserver?.disconnect();
  pageNode.innerHTML = pages[name]();
  pageNode.setAttribute("aria-busy", "false");
  if ($("canvas", pageNode)) mountChart();
  renderUpdate();
}

function mountChart() {
  const canvas = $("canvas", pageNode);
  const tooltip = $(".chart-tooltip", pageNode);
  const context = canvas.getContext("2d");
  const data = inRange(state.portfolio.history);
  const values = data.map(({value}) => value);
  const minimum = Math.min(...values);
  const maximum = Math.max(...values);
  const padding = Math.max((maximum - minimum) * 0.22, maximum * 0.012);
  const floor = minimum - padding;
  const ceiling = maximum + padding;
  let points = [];
  let cursor = -1;
  const scaleLabel = (value) => {
    if (value >= 1e9) return `₩${(value / 1e9).toFixed(2)}B`;
    if (value >= 1e6) return `₩${(value / 1e6).toFixed(maximum - minimum < 1e6 ? 2 : 1)}M`;
    if (value >= 1e3) return `₩${(value / 1e3).toFixed(maximum - minimum < 1e3 ? 1 : 0)}K`;
    return money(value);
  };

  function paint() {
    const {width, height} = canvas.getBoundingClientRect();
    if (width <= 0 || height <= 0) return;
    const ratio = window.devicePixelRatio || 1;
    canvas.width = Math.round(width * ratio);
    canvas.height = Math.round(height * ratio);
    context.scale(ratio, ratio);
    const left = width < 400 ? 52 : 58;
    const right = width - 9;
    const top = 8;
    const bottom = height - 24;
    context.font = "11px Pretendard, sans-serif";
    context.textBaseline = "middle";
    for (let index = 0; index <= 4; index++) {
      const fraction = index / 4;
      const y = top + fraction * (bottom - top);
      context.fillStyle = "#91a096";
      context.fillText(scaleLabel(ceiling - fraction * (ceiling - floor)), 0, y);
      context.beginPath();
      context.moveTo(left, y);
      context.lineTo(right, y);
      context.strokeStyle = "#2b362e";
      context.stroke();
    }
    points = data.map((point, index) => ({
      x: left + (data.length === 1 ? 0.5 : index / (data.length - 1)) * (right - left),
      y: bottom - (point.value - floor) / (ceiling - floor) * (bottom - top),
    }));
    const first = points[0];
    const last = points.at(-1);
    if (points.length > 1) {
      const fill = context.createLinearGradient(0, top, 0, bottom);
      fill.addColorStop(0, "rgba(127, 235, 171, .24)");
      fill.addColorStop(1, "rgba(127, 235, 171, 0)");
      context.beginPath();
      context.moveTo(first.x, bottom);
      for (const point of points) context.lineTo(point.x, point.y);
      context.lineTo(last.x, bottom);
      context.closePath();
      context.fillStyle = fill;
      context.fill();
      context.beginPath();
      context.moveTo(first.x, first.y);
      for (const point of points.slice(1)) context.lineTo(point.x, point.y);
      context.strokeStyle = "#83efb5";
      context.lineWidth = 2;
      context.lineJoin = "round";
      context.stroke();
    }
    context.fillStyle = "#91a096";
    const labelCount = Math.min(width < 400 ? 4 : 6, points.length);
    for (let index = 0; index < labelCount; index++) {
      const pointIndex = labelCount === 1 ? 0 : Math.round(index / (labelCount - 1) * (points.length - 1));
      const text = data[pointIndex].date.slice(5).replace("-", "/");
      const x = Math.min(Math.max(left, points[pointIndex].x - context.measureText(text).width / 2), width - context.measureText(text).width);
      context.fillText(text, x, height - 8);
    }
    const active = points[cursor] || last;
    if (cursor >= 0) {
      context.beginPath();
      context.moveTo(active.x, top);
      context.lineTo(active.x, bottom);
      context.setLineDash([4, 4]);
      context.lineWidth = 1;
      context.strokeStyle = "#89aa95";
      context.stroke();
      context.setLineDash([]);
    }
    context.beginPath();
    context.arc(active.x, active.y, 7, 0, Math.PI * 2);
    context.fillStyle = "#83efb53c";
    context.fill();
    context.beginPath();
    context.arc(active.x, active.y, 3.5, 0, Math.PI * 2);
    context.fillStyle = "#a0f7c3";
    context.fill();
    tooltip.hidden = cursor < 0;
    if (cursor >= 0) {
      tooltip.textContent = `${data[cursor].date}  ${money(data[cursor].value)}`;
      tooltip.style.left = `${Math.max(0, Math.min(active.x - tooltip.offsetWidth / 2, width - tooltip.offsetWidth))}px`;
      tooltip.style.top = `${Math.max(0, active.y - 37)}px`;
    }
  }

  canvas.addEventListener("pointermove", (event) => {
    const x = event.clientX - canvas.getBoundingClientRect().left;
    cursor = points.reduce((best, point, index) => Math.abs(x - point.x) < Math.abs(x - points[best].x) ? index : best, 0);
    paint();
  });
  canvas.addEventListener("pointerleave", () => { cursor = -1; paint(); });
  canvas.addEventListener("blur", () => { cursor = -1; paint(); });
  canvas.addEventListener("keydown", (event) => {
    if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
    event.preventDefault();
    const current = cursor < 0 ? (event.key === "ArrowLeft" ? data.length : -1) : cursor;
    cursor = Math.max(0, Math.min(data.length - 1, current + (event.key === "ArrowLeft" ? -1 : 1)));
    paint();
  });
  chartObserver = new ResizeObserver(paint);
  chartObserver.observe(canvas);
  if (document.fonts.status === "loading") document.fonts.ready.then(() => { if (canvas.isConnected) paint(); });
}

function toast(message, failed = false) {
  const element = $("#toast");
  element.textContent = message;
  element.classList.toggle("error-box", failed);
  element.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { element.hidden = true; }, 3800);
}

async function api(path, data) {
  const options = {cache: "no-store"};
  if (data !== undefined) Object.assign(options, {
    method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(data),
  });
  const response = await fetch(path, options);
  if (!response.headers.get("content-type")?.startsWith("application/json")) {
    throw new Error("서버 응답을 확인할 수 없습니다.");
  }
  const payload = await response.json();
  if (!response.ok) throw new Error(payload.error || "작업을 완료하지 못했습니다.");
  return payload;
}

function updateNotifications() {
  if (!state) return;
  $(".notification-dot").hidden = !state.activity.length || state.activity[0].id === readActivity;
  const menu = $("#notifications");
  if (!menu.hidden) {
    menu.innerHTML = `<h2>최근 알림</h2>${activityList(state.activity, 3)}<a class="text-link" href="#activity">실행 기록 보기 ${icon("arrow-right-line")}</a>`;
  }
}

async function refresh(force = false) {
  if (refreshing && !force) return;
  refreshing = true;
  const previous = state;
  try {
    const next = await api("/api/state");
    if (state && new Date(state.serverTime) > new Date(next.serverTime)) return;
    state = next;
    const engine = $("#engine-caption");
    engine.innerHTML = '<span class="dot"></span>연결됨';
    engine.classList.remove("off");
    const changed = ["activity", "settings", "portfolio", "videos"].some((key) => JSON.stringify(previous?.[key]) !== JSON.stringify(next[key]));
    const protectedView = ["stock", "settings"].includes(pageName()) || pageNode.contains(document.activeElement);
    if (force || !previous || (changed && !protectedView && !dialog.open)) renderPage();
    if ($("#shorts-feedback") && JSON.stringify(previous?.shorts) !== JSON.stringify(next.shorts)) {
      $("#shorts-feedback").innerHTML = shortsFeedback();
    }
    if ($("#kis-market")) $("#kis-market").innerHTML = brokerMarket();
    if ($("#kis-controls") && ["mode", "enabled", "hasUncertain", "profiles"].some((key) =>
      JSON.stringify(previous?.broker?.[key]) !== JSON.stringify(next.broker[key]))) {
      $("#kis-controls").innerHTML = brokerControls();
    }
    if (JSON.stringify(previous?.youtubeConnection) !== JSON.stringify(next.youtubeConnection)) {
      if ($("#youtube-channel")) $("#youtube-channel").innerHTML = channelPanel();
      if ($(".shorts-panel") && previous?.youtubeConnection.channel?.id !== next.youtubeConnection.channel?.id) {
        $(".shorts-panel").outerHTML = shortsPanel();
      }
      const oauthStatus = $("#oauth-status", dialog);
      if (oauthStatus && !next.youtubeConnection.pending) {
        const channel = next.youtubeConnection.channel;
        oauthStatus.textContent = next.youtubeConnection.error || (channel ? `${channel.title} 채널이 연결됐습니다.` : "연결이 종료됐습니다.");
        $("#oauth-link", dialog).hidden = true;
      }
    }
    if (selectedVideo && dialog.open) {
      const latest = next.videos.find((video) => video.id === selectedVideo);
      const earlier = previous?.videos.find((video) => video.id === selectedVideo);
      if (latest && (latest.status !== earlier?.status || latest.error !== earlier?.error)) openVideo(latest.id);
    }
    updateNotifications();
  } catch {
    if (!state) {
      pageNode.innerHTML = `<div class="loading">워크스페이스에 연결하지 못했습니다. ${button("다시 시도", "refresh-line", "refresh", "ghost sm")}</div>`;
      pageNode.setAttribute("aria-busy", "false");
    }
    const engine = $("#engine-caption");
    engine.innerHTML = '<span class="dot"></span>연결 끊김';
    engine.classList.add("off");
  } finally {
    refreshing = false;
  }
}

function openDialog(title, description, content) {
  dialog.innerHTML = `<div class="dialog-body">
    <div class="dialog-head"><div><h2 id="dialog-title">${title}</h2>${description ? `<p>${description}</p>` : ""}</div>
      <button type="button" class="icon-button" aria-label="닫기" data-action="close">${icon("close-line")}</button></div>
    ${content}</div>`;
  dialog.setAttribute("aria-labelledby", "dialog-title");
  if (!dialog.open) dialog.showModal();
}

function openNewVideo() {
  selectedVideo = undefined;
  openDialog("영상 초안 만들기", "주제와 핵심 내용으로 장면별 자막 대본을 만듭니다.", `<form class="form" data-form="video">
    <div class="field"><label for="topic">영상 주제</label><input id="topic" name="topic" maxlength="65" placeholder="예: 책상 위를 정리하는 3가지 방법" required autofocus></div>
    <div class="field"><label for="format">영상 형식</label><select id="format" name="format">${formatOptions(state.settings.defaultFormat)}</select></div>
    <div class="field"><label for="notes">핵심 내용 (선택)</label><textarea id="notes" name="notes" maxlength="600" placeholder="장면별로 강조할 내용을 한 줄씩 적어 주세요."></textarea>
    <small>최대 4줄, 한 줄에 150자까지 입력할 수 있습니다.</small></div>
    <div class="form-footer"><button type="submit" class="button primary">${icon("add-line")} 초안 생성</button></div>
    <span class="form-error" role="alert" hidden></span>
  </form>`);
}

function openImport() {
  selectedVideo = undefined;
  openDialog("가격 데이터 가져오기", "원화로 표시된 일별 종가를 추가하세요.", `<form class="form" data-form="import">
    <div class="field"><label for="import-symbol">종목 코드</label><input id="import-symbol" name="symbol" placeholder="예: 005930" maxlength="15" required autofocus></div>
    <div class="field"><label for="csv-file">CSV 파일 (선택)</label><input id="csv-file" name="file" type="file" accept=".csv,text/csv"></div>
    <div class="field"><label for="csv-content">또는 CSV 붙여넣기</label><textarea id="csv-content" name="csv" placeholder="date,close&#10;2026-11-02,68000&#10;2026-11-03,68700"></textarea>
    <small>UTF-8, 첫 줄 date,close, 날짜 YYYY-MM-DD. 같은 종목을 가져오면 해당 종가 데이터가 교체됩니다.</small></div>
    <div class="form-footer"><button type="submit" class="button primary">${icon("file-upload-line")} 가져오기</button></div>
    <span class="form-error" role="alert" hidden></span>
  </form>`);
}

function openBrokerConnection() {
  openDialog("한국투자증권 계좌 연결", "KIS Developers에서 발급한 계좌 모드별 앱 키를 입력하세요.", `<form class="form" data-form="kis-connect">
    <div class="field"><label for="connect-mode">계좌 모드</label><select id="connect-mode" name="mode">${kisModeOptions(state.broker.mode)}</select></div>
    <div class="field-grid">
      <div class="field"><label for="kis-account">계좌번호 (앞 8자리)</label><input id="kis-account" name="account" inputmode="numeric" pattern="[0-9]{8}" maxlength="8" required></div>
      <div class="field"><label for="kis-product">계좌 상품코드 (2자리)</label><input id="kis-product" name="product" inputmode="numeric" pattern="[0-9]{2}" maxlength="2" placeholder="01" required></div>
    </div>
    <div class="field"><label for="kis-key">앱 키</label><input id="kis-key" name="appKey" type="password" autocomplete="off" maxlength="256" required></div>
    <div class="field"><label for="kis-secret">앱 보안 키</label><input id="kis-secret" name="appSecret" type="password" autocomplete="off" maxlength="512" required></div>
    <div class="form-footer"><button class="button primary" type="submit">계좌 확인 및 연결</button></div>
    <span class="form-error" role="alert" hidden></span>
  </form>`);
}

function openBrokerStart() {
  const {mode, symbol, maxOrderKrw, profiles, activeProfile} = state.broker;
  openDialog(mode === "real" ? "실계좌 자동매매 시작" : "KIS 모의 자동매매 시작",
    `${kisModes[mode]} ${escapeText(profiles[mode])} · 종목 ${escapeText(symbol)} · 주문당 최대 ${money(maxOrderKrw)}`,
    `<form class="form" data-form="kis-start" data-mode="${mode}" data-symbol="${escapeText(symbol)}" data-maximum="${maxOrderKrw}" data-profile="${escapeText(activeProfile)}">
    <p class="data-description">${mode === "real" ? "지정가 매수·매도 주문이 실제로 증권사에 전송됩니다." : "매수·매도 주문은 KIS 모의 계좌에서 실행됩니다."} 신규 주문 중지 버튼으로 자동매매를 멈출 수 있습니다.</p>
    <div class="form-footer"><button class="button primary" type="submit">${mode === "real" ? "실계좌 주문 시작" : "모의 계좌 주문 시작"}</button></div>
    <span class="form-error" role="alert" hidden></span>
  </form>`);
}

function openBrokerResolve() {
  openDialog("미확인 주문 확인", "해당 거래일의 KIS 주문 내역에서 접수 여부를 확인하세요.", `<form class="form" data-form="kis-resolve">
    <div class="field"><label for="kis-order-number">확인한 주문번호</label><input id="kis-order-number" name="orderNumber" inputmode="numeric" pattern="[0-9]{1,20}" maxlength="20"></div>
    <label class="toggle-control">KIS에서 접수된 주문이 없음을 확인했습니다 <input type="checkbox" name="confirmedAbsent"></label>
    <div class="form-footer"><button class="button primary" type="submit">확인 결과 저장</button></div>
    <span class="form-error" role="alert" hidden></span>
  </form>`);
}

function openYoutubeConnection() {
  openDialog("YouTube 채널 연결", "Google Cloud에서 만든 데스크톱 앱 유형의 OAuth 클라이언트를 사용하세요.", `<form class="form" data-form="youtube-connect">
    <div class="field"><label for="youtube-client">OAuth 클라이언트 ID</label><input id="youtube-client" name="clientId" maxlength="170" autocomplete="off" required></div>
    <div class="field"><label for="youtube-secret">OAuth 클라이언트 보안 비밀번호</label><input id="youtube-secret" name="clientSecret" type="password" autocomplete="off" maxlength="256" required></div>
    <div class="form-footer"><button class="button primary" type="submit">Google 인증 준비</button></div>
    <span class="form-error" role="alert" hidden></span>
  </form>`);
}

function openVideo(id) {
  const video = state.videos.find((item) => item.id === id);
  if (!video) return;
  selectedVideo = id;
  let actions = "";
  let media = "";
  if (video.status === "draft") {
    actions = button("MP4 만들기", "film-line", "render-video", "primary", `data-id="${id}"`);
  }
  if (["ready", "uploading", "uploaded", "scheduled"].includes(video.status)) {
    media = `<video class="preview-video" src="/media/${id}.mp4" controls preload="metadata" playsinline aria-label="제작 영상"></video>`;
    actions += `<a class="button ghost" href="/media/${id}.mp4" download="${escapeText(video.title)}.mp4">${icon("download-2-line")} MP4 다운로드</a>`;
  }
  if (video.status === "ready" && video.format === "short" && !video.hasUploadSession) {
    actions += button("다시 제작", "refresh-line", "render-video", "ghost", `data-id="${id}" data-remake="true"`);
  }
  if (["uploaded", "scheduled"].includes(video.status)) {
    actions += `<a class="button" href="https://youtu.be/${video.youtubeId}" target="_blank" rel="noopener noreferrer">YouTube에서 보기 ${icon("arrow-right-up-line")}</a>`;
  } else if (video.status === "ready" && state.youtubeConfigured) {
    if (!video.hasUploadSession || !video.publishAt) {
      actions += button("비공개 업로드", "upload-cloud-2-line", "upload-video", "ghost", `data-id="${id}"`);
    }
    if (state.youtubeConnection.channel && (!video.hasUploadSession || video.publishAt)) {
      actions += button(video.hasUploadSession ? "예약 업로드 이어서" : "예약 업로드", "calendar-2-line", "schedule-video", "primary", `data-id="${id}"`);
    }
  }

  const published = video.publishAt ? new Date(video.publishAt) : null;
  const status = `<div class="status-row">${pill(statusLabels[video.status], video.status)}
    ${video.renderInfo ? `<span>1080p · ${video.renderInfo.narration ? "한국어 내레이션" : "배경음"}</span>` : ""}
    ${published ? `<span>공개 요청 ${shortDate.format(published)} ${clock.format(published)} KST</span>` : ""}</div>`;
  const message = video.error ? `<p class="form-error" role="alert">${escapeText(video.error)}</p>` : "";
  const plan = video.productionPlan;
  const planning = plan ? `<span class="field-title">이 쇼츠에 반영한 구성</span>
    <p class="description">${escapeText(plan.styleLabel)} 오프닝 · 목표 ${plan.targetSeconds}초${video.renderInfo ? ` · 완성 ${video.renderInfo.seconds}초` : ""}
    ${plan.paletteLabel ? ` · ${escapeText(plan.paletteLabel)}` : ""}<br>
    ${plan.commonStyle ? `${plan.channels}개 채널, ${plan.sampleSize}편에서 반복된 제목 구성을 적용했습니다.` : "선택한 소재의 제목을 바탕으로 첫 장면을 구성했습니다."}</p>` : "";
  const scenes = video.scenes.map((scene) => `<li><strong>${escapeText(scene.label)}</strong>${escapeText(scene.text)}</li>`).join("");
  openDialog(escapeText(video.title), formats[video.format], `${status}${message}${media}${planning}
    <span class="field-title">장면별 대본</span><ul class="script-list">${scenes}</ul>
    <span class="field-title">영상 설명</span><p class="description">${escapeText(video.description)}</p>
    ${video.shortSource ? `<a class="text-link" href="https://youtu.be/${escapeText(video.shortSource.videoId)}" target="_blank" rel="noopener noreferrer">참고 영상 ${icon("arrow-right-up-line")}</a>` : ""}
    ${video.status === "rendering" ? '<p class="empty">영상 제작이 끝나면 이 화면에 표시됩니다.</p>' : ""}
    ${actions ? `<div class="form-footer">${actions}</div>` : ""}`);
}

function confirmUpload(id, scheduled) {
  const video = state.videos.find((item) => item.id === id);
  selectedVideo = undefined;
  const channel = state.youtubeConnection.channel?.title || "인증 정보에 연결된 채널";
  openDialog(scheduled ? "YouTube 예약 업로드" : "YouTube 비공개 업로드", `‘${escapeText(video.title)}’을 ${escapeText(channel)}로 전송합니다.`, `<form class="form" data-form="upload" data-id="${id}" data-scheduled="${scheduled}" data-channel="${escapeText(state.youtubeConnection.channel?.id)}">
    <div class="field"><label for="kids">아동용 콘텐츠인가요?</label><select id="kids" name="kids" required>
    <option value="">선택해 주세요</option><option value="no" ${video.madeForKids === false ? "selected" : ""}>아니요</option><option value="yes" ${video.madeForKids === true ? "selected" : ""}>예</option></select></div>
    ${scheduled && !video.hasUploadSession ? `<div class="field"><label for="publish-at">공개 시간 (한국 표준시)</label>
      <input id="publish-at" name="publishAt" type="datetime-local" value="${escapeText(video.publishAt?.slice(0, 16))}" required></div>` : ""}
    <div class="form-footer"><button class="button primary" type="submit">${icon("upload-cloud-2-line")} ${scheduled ? "공개 예약 전송" : "비공개로 전송"}</button></div>
    <span class="form-error" role="alert" hidden></span>
  </form>`);
}

async function integrationAction(route, payload, message) {
  try {
    await api(route, payload);
    await refresh(true);
    toast(message);
  } catch (error) {
    toast(error.message, true);
  }
}

function toggleMenu(value) {
  const menu = $("#sidebar");
  const open = value ?? !menu.classList.contains("menu-open");
  menu.classList.toggle("menu-open", open);
  $(".sidebar-shade").hidden = !open;
  $(".mobile-menu").setAttribute("aria-expanded", String(open));
}

function toggleNotifications(value) {
  const menu = $("#notifications");
  const open = value ?? menu.hidden;
  menu.hidden = !open;
  $(".notification-button").setAttribute("aria-expanded", String(open));
  if (open) readActivity = state?.activity[0]?.id;
  updateNotifications();
}

async function runWork(buttonNode) {
  buttonNode.disabled = true;
  try {
    const kind = buttonNode.dataset.kind;
    await api("/api/run", {kind});
    await refresh(true);
    toast({all: "모의매매 계산과 유튜브 초안 생성을 완료했습니다.", stock: "모의매매 계산이 완료됐습니다."}[kind]);
  } catch (error) {
    toast(error.message, true);
  } finally {
    buttonNode.disabled = false;
  }
}

async function requestRender(buttonNode) {
  const id = buttonNode.dataset.id;
  buttonNode.disabled = true;
  try {
    await api(`/api/videos/${id}/render`, {remake: buttonNode.dataset.remake === "true"});
    await refresh(true);
    toast("MP4 생성을 시작했습니다.");
  } catch (error) {
    toast(error.message, true);
  } finally {
    buttonNode.disabled = false;
  }
}

document.addEventListener("click", (event) => {
  const control = event.target.closest("[data-action]");
  if (!event.target.closest(".notification-button, #notifications") && !$("#notifications").hidden) toggleNotifications(false);
  if (!control) return;
  const {action, days, id} = control.dataset;
  switch (action) {
    case "toggle-menu": toggleMenu(); break;
    case "notifications": toggleNotifications(); break;
    case "refresh": refresh(true); break;
    case "range":
      range = Number(days);
      renderPage();
      $(`[data-days="${range}"]`)?.focus({preventScroll: true});
      break;
    case "run": runWork(control); break;
    case "video": openVideo(id); break;
    case "new-video": openNewVideo(); break;
    case "import": openImport(); break;
    case "render-video": requestRender(control); break;
    case "upload-video": confirmUpload(id, false); break;
    case "schedule-video": confirmUpload(id, true); break;
    case "youtube-connect": openYoutubeConnection(); break;
    case "youtube-disconnect": integrationAction("/api/youtube/disconnect", {}, "채널 연결을 해제했습니다."); break;
    case "shorts-shortcut": {
      const form = $('[data-form="shorts-command"]');
      $("#shorts-command", form).value = control.dataset.command;
      form.requestSubmit();
      break;
    }
    case "kis-connect": openBrokerConnection(); break;
    case "kis-start": openBrokerStart(); break;
    case "kis-stop": integrationAction("/api/kis/enable", {enabled: false}, "신규 주문을 중지했습니다."); break;
    case "kis-resolve": openBrokerResolve(); break;
    case "close": dialog.close(); break;
    case "check-update": window.flowdeskDesktop.checkForUpdates().then(updateChanged).catch(() => toast("업데이트 상태를 확인하지 못했습니다.", true)); break;
    case "install-update": window.flowdeskDesktop.applyUpdate().then(updateChanged).catch(() => toast("업데이트를 시작하지 못했습니다.", true)); break;
  }
});

dialog.addEventListener("close", () => { selectedVideo = undefined; });
window.addEventListener("hashchange", () => {
  toggleMenu(false);
  toggleNotifications(false);
  if (dialog.open) dialog.close();
  renderPage();
  window.scrollTo(0, 0);
});

async function submitForm(form, fields) {
  const read = (name) => fields.get(name);
  const formName = form.dataset.form;
  if (formName === "strategy") {
    await api("/api/settings", {
      symbol: read("symbol"), capital: Number(read("capital")), allocation: Number(read("allocation")),
      shortWindow: Number(read("shortWindow")), longWindow: Number(read("longWindow")),
    });
    return "전략을 저장하고 모의 결과를 계산했습니다.";
  }
  if (formName === "settings") {
    await api("/api/settings", {
      stockEnabled: fields.has("stockEnabled"), stockTime: read("stockTime"),
      youtubeEnabled: fields.has("youtubeEnabled"), youtubeTime: read("youtubeTime"),
      defaultTopic: read("defaultTopic"), defaultFormat: read("defaultFormat"), autoRender: fields.has("autoRender"),
      ...(state.localIntegrations ? {
        autoUpload: fields.has("autoUpload"), publishTime: read("publishTime"),
        youtubeKids: read("youtubeKids") ? read("youtubeKids") === "yes" : null,
        youtubeQueue: read("youtubeQueue").split(/\r?\n/).map((value) => value.trim()).filter(Boolean),
      } : {}),
    });
    return "예약 설정을 저장했습니다.";
  }
  if (formName === "import") {
    const file = read("file");
    if (file.size > 900_000) throw new Error("CSV 파일은 900 KB까지 가져올 수 있습니다.");
    const source = file.size ? await file.text() : read("csv");
    await api("/api/prices", {symbol: read("symbol"), csv: source});
    dialog.close();
    return "종가를 가져와 모의 결과를 계산했습니다.";
  }
  if (formName === "video") {
    const created = await api("/api/videos", {topic: read("topic"), format: read("format"), notes: read("notes")});
    await refresh(true);
    if (dialog.open && form.isConnected) openVideo(created.id);
    return "영상 초안을 만들었습니다.";
  }
  if (formName === "kis-connect") {
    await api("/api/kis/connect", {mode: read("mode"), account: read("account").trim(), product: read("product").trim(),
      appKey: read("appKey").trim(), appSecret: read("appSecret").trim()});
    dialog.close();
    return "KIS 계좌를 확인하고 연결했습니다.";
  }
  if (formName === "kis-settings") {
    await api("/api/kis/settings", {mode: read("mode"), symbol: read("symbol").toUpperCase(), maxOrderKrw: Number(read("max")),
      shortWindow: Number(read("short")), longWindow: Number(read("long"))});
    return "KIS 자동매매 설정을 저장했습니다.";
  }
  if (formName === "kis-start") {
    await api("/api/kis/enable", {enabled: true, confirmed: {
      mode: form.dataset.mode, symbol: form.dataset.symbol, maxOrderKrw: Number(form.dataset.maximum), profile: form.dataset.profile,
    }});
    dialog.close();
    return "KIS 자동매매를 켰습니다.";
  }
  if (formName === "kis-resolve") {
    await api("/api/kis/resolve", {orderNumber: read("orderNumber"), confirmedAbsent: fields.has("confirmedAbsent")});
    dialog.close();
    return "주문 확인 결과를 저장했습니다.";
  }
  if (formName === "youtube-connect") {
    const {url} = await api("/api/youtube/connect", {clientId: read("clientId").trim(), clientSecret: read("clientSecret").trim()});
    if (dialog.open && form.isConnected) openDialog("Google에서 채널 선택", "Google 창에서 업로드할 YouTube 채널을 선택하세요.",
      `<p class="data-description" id="oauth-status" role="status">Google 인증을 기다리고 있습니다.</p>
        <a class="button primary" id="oauth-link" href="${escapeText(url)}" target="_blank" rel="noopener noreferrer">Google에서 계속 ${icon("arrow-right-up-line")}</a>`);
    return "Google 인증을 준비했습니다.";
  }
  if (formName === "shorts-settings") {
    const result = await api("/api/shorts/settings", {enabled: fields.has("enabled"),
      times: [read("first"), read("second")], madeForKids: read("kids") ? read("kids") === "yes" : null,
      channelId: state.youtubeConnection.channel?.id});
    return result.message;
  }
  if (formName === "shorts-command") {
    const result = await api("/api/shorts/command", {command: read("command")});
    return result.message;
  }
  const id = form.dataset.id;
  const video = state.videos.find((item) => item.id === id);
  const scheduled = form.dataset.scheduled === "true";
  const publishAt = scheduled ? (video.hasUploadSession ? video.publishAt : read("publishAt")) : null;
  await api(`/api/videos/${id}/upload`, {madeForKids: read("kids") === "yes", publishAt, channelId: form.dataset.channel || null});
  await refresh(true);
  if (dialog.open && form.isConnected) openVideo(id);
  return scheduled ? "예약 업로드를 시작했습니다." : "비공개 업로드를 시작했습니다.";
}

document.addEventListener("submit", async (event) => {
  const form = event.target;
  if (!form.matches("[data-form]")) return;
  event.preventDefault();
  const submit = $('button[type="submit"]', form);
  const errorNode = $(".form-error", form);
  submit.disabled = true;
  errorNode.hidden = true;
  try {
    const message = await submitForm(form, new FormData(form));
    await refresh(true);
    toast(message);
  } catch (error) {
    errorNode.textContent = error.message;
    errorNode.hidden = false;
  } finally {
    submit.disabled = false;
  }
});

refresh(true);
if (window.flowdeskDesktop) {
  window.flowdeskDesktop.onUpdateState(updateChanged);
  window.flowdeskDesktop.updateState().then(updateChanged).catch(() => {});
}
setInterval(() => { if (!document.hidden) refresh(); }, 3500);
document.addEventListener("visibilitychange", () => { if (!document.hidden) refresh(); });
