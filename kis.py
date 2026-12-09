"""KIS Open API for domestic KRX cash orders and live market observations."""
import json
import re
import threading
import time as clock
import uuid
from datetime import datetime, time, timedelta
from urllib import error, parse, request

BASE = {
    "paper": "https://openapivts.koreainvestment.com:29443",
    "real": "https://openapi.koreainvestment.com:9443",
}
STOCK = "/uapi/domestic-stock/v1/"
ACTIVE_ORDERS = {"sending", "pending", "uncertain"}
POLL_SECONDS = 5
MAX_QUOTE_AGE = timedelta(seconds=20)


class KisUnavailable(RuntimeError):
    pass


class KisRejected(RuntimeError):
    pass


def credentials(payload):
    mode = payload.get("mode")
    values = {key: payload.get(key) for key in ("account", "product", "appKey", "appSecret")}
    if not isinstance(mode, str) or mode not in BASE:
        raise ValueError("실계좌 또는 KIS 모의 계좌를 선택하세요.")
    for key, pattern in (("account", r"[0-9]{8}"), ("product", r"[0-9]{2}"),
                         ("appKey", r"[A-Za-z0-9+/=_\-]{8,256}"), ("appSecret", r"[A-Za-z0-9+/=_\-]{8,512}")):
        if not isinstance(values[key], str) or not re.fullmatch(pattern, values[key]):
            raise ValueError("계좌번호 8자리, 상품코드 2자리, 그리고 KIS 앱 키와 보안 키를 확인하세요.")
    return mode, values


class KisClient:
    def __init__(self, mode, profile, save_token):
        self.mode = mode
        self.profile = profile
        self.save_token = save_token
        self.last_request = 0

    def json(self, endpoint, *, params=None, body=None, headers=None):
        target = BASE[self.mode] + endpoint
        if params is not None:
            target += "?" + parse.urlencode(params)
        data = json.dumps(body).encode() if body is not None else None
        req = request.Request(target, data=data, headers={"Content-Type": "application/json", **(headers or {})})
        clock.sleep(max(0, self.last_request + 0.55 - clock.monotonic()))
        self.last_request = clock.monotonic()
        try:
            with request.urlopen(req, timeout=12) as response:
                result = json.load(response)
        except (OSError, ValueError) as exc:
            suffix = f" (HTTP {exc.code})" if isinstance(exc, error.HTTPError) else ""
            raise KisUnavailable(f"KIS 응답을 확인하지 못했습니다.{suffix}") from None
        if not isinstance(result, dict):
            raise KisUnavailable("KIS 응답 형식을 확인하지 못했습니다.")
        return result

    def headers(self, tr_id):
        if not self.profile.get("token") or self.profile.get("expires", 0) - 60 <= clock.time():
            result = self.json("/oauth2/tokenP", body={
                "grant_type": "client_credentials", "appkey": self.profile["appKey"], "appsecret": self.profile["appSecret"],
            })
            try:
                self.profile.update(token=result["access_token"], expires=clock.time() + int(result["expires_in"]))
            except (KeyError, TypeError, ValueError):
                raise KisUnavailable("KIS 토큰을 발급하지 못했습니다. 계좌 모드와 앱 키를 확인하세요.") from None
            self.save_token(self.mode, self.profile)
        return {
            "authorization": f"Bearer {self.profile['token']}", "appkey": self.profile["appKey"],
            "appsecret": self.profile["appSecret"], "tr_id": tr_id, "custtype": "P",
        }

    def call(self, endpoint, tr_id, *, params=None, body=None, headers=None):
        result = self.json(STOCK + endpoint, params=params, body=body, headers=headers or self.headers(tr_id))
        if result.get("rt_cd") is None:
            raise KisUnavailable("KIS에서 정상적인 처리 응답을 받지 못했습니다.")
        if str(result["rt_cd"]) != "0":
            code = str(result.get("msg_cd", ""))
            if code in {"EGW00123", "EGW00121"}:
                self.profile.pop("token", None)
                self.save_token(self.mode, self.profile)
            suffix = f" ({code})" if re.fullmatch(r"[A-Z0-9]{3,16}", code) else ""
            raise KisRejected(f"KIS가 요청을 거절했습니다.{suffix}")
        return result

    def account_params(self):
        return {"CANO": self.profile["account"], "ACNT_PRDT_CD": self.profile["product"]}

    def validate_account(self):
        self.call("trading/inquire-balance", "TTTC8434R" if self.mode == "real" else "VTTC8434R", params={
            **self.account_params(), "AFHR_FLPR_YN": "N", "OFL_YN": "", "INQR_DVSN": "02", "UNPR_DVSN": "01",
            "FUND_STTL_ICLD_YN": "N", "FNCG_AMT_AUTO_RDPT_YN": "N", "PRCS_DVSN": "00",
            "CTX_AREA_FK100": "", "CTX_AREA_NK100": "",
        })

    def quote(self, symbol, now):
        data = self.call("quotations/inquire-ccnl", "FHKST01010300", params={
            "FID_COND_MRKT_DIV_CODE": "J", "FID_INPUT_ISCD": symbol,
        })
        try:
            row = data["output"][0]
            stamp = datetime.combine(now.date(), datetime.strptime(row["stck_cntg_hour"], "%H%M%S").time(), now.tzinfo)
            price = int(row["stck_prpr"])
            if price > 0:
                return price, stamp
        except (KeyError, IndexError, TypeError, ValueError):
            pass
        raise KisUnavailable("KIS에서 국내주식 체결 시세를 받지 못했습니다.")

    def close_bars(self, symbol, now):
        data = self.call("quotations/inquire-time-itemchartprice", "FHKST03010200", params={
            "FID_COND_MRKT_DIV_CODE": "J", "FID_INPUT_ISCD": symbol,
            "FID_INPUT_HOUR_1": now.strftime("%H%M%S"), "FID_PW_DATA_INCU_YN": "N", "FID_ETC_CLS_CODE": "",
        })
        current_minute = minute(now)
        bars = {}
        for row in data.get("output2", []):
            if row.get("stck_bsop_date") != now.strftime("%Y%m%d"):
                continue
            try:
                trade_time = datetime.strptime(row["stck_cntg_hour"], "%H%M%S").time()
                stamp = minute(datetime.combine(now.date(), trade_time, now.tzinfo))
                price = int(row["stck_prpr"])
                if stamp < current_minute and price > 0:
                    bars.setdefault(stamp, price)
            except (KeyError, ValueError, TypeError):
                continue
        return sorted(bars.items())

    def market_open(self, now):
        day = now.strftime("%Y%m%d")
        data = self.call("quotations/chk-holiday", "CTCA0903R", params={"BASS_DT": day, "CTX_AREA_FK": "", "CTX_AREA_NK": ""})
        return any(row["bass_dt"] == day and row["opnd_yn"] == "Y" for row in data.get("output", []))

    def order_transaction(self, side):
        return ("TTTC" if self.mode == "real" else "VTTC") + ("0012U" if side == "buy" else "0011U")

    def submit_order(self, order, headers):
        data = self.call("trading/order-cash", headers["tr_id"], headers=headers, body={
            **self.account_params(), "PDNO": order["symbol"], "ORD_DVSN": "00",
            "ORD_QTY": str(order["quantity"]), "ORD_UNPR": str(order["price"]), "EXCG_ID_DVSN_CD": "KRX",
            "SLL_TYPE": "01" if order["side"] == "sell" and self.mode == "real" else "", "CNDT_PRIC": "",
        })
        try:
            row = data["output"]
            if re.fullmatch(r"[0-9]{1,20}", row["ODNO"]):
                return {"orderNumber": row["ODNO"], "branch": row.get("KRX_FWDG_ORD_ORGNO", "")}
        except (KeyError, TypeError):
            pass
        raise KisUnavailable("KIS 주문번호를 확인하지 못했습니다.")

    def reconcile(self, order, today):
        day = datetime.fromisoformat(order["created"]).strftime("%Y%m%d")
        data = self.call("trading/inquire-daily-ccld", "TTTC0081R" if self.mode == "real" else "VTTC0081R", params={
            **self.account_params(), "INQR_STRT_DT": day, "INQR_END_DT": day,
            "SLL_BUY_DVSN_CD": "00", "PDNO": order["symbol"], "CCLD_DVSN": "00", "INQR_DVSN": "00",
            "INQR_DVSN_3": "01", "ORD_GNO_BRNO": order.get("branch", ""), "ODNO": order["orderNumber"],
            "INQR_DVSN_1": "", "CTX_AREA_FK100": "", "CTX_AREA_NK100": "",
            **({"EXCG_ID_DVSN_CD": "KRX"} if self.mode == "real" else {}),
        })
        for row in data.get("output1", []):
            try:
                if row["odno"].lstrip("0") != order["orderNumber"].lstrip("0") or row["pdno"] != order["symbol"]:
                    continue
                side = {"01": "sell", "02": "buy"}.get(row["sll_buy_dvsn_cd"])
                if side != order["side"] or int(row["ord_qty"]) != order["quantity"] or int(row["ord_unpr"]) != order["price"]:
                    continue
                filled, remaining = int(row["tot_ccld_qty"]), int(row["rmn_qty"])
                if not order.get("filled", 0) <= filled <= order["quantity"] or remaining < 0:
                    continue
                if filled == order["quantity"]:
                    status = "filled"
                elif row.get("cncl_yn") == "Y":
                    status = "cancelled"
                elif remaining == 0 and int(row.get("rjct_qty") or 0) > 0:
                    status = "rejected"
                elif day < today.strftime("%Y%m%d"):
                    status = "expired"
                else:
                    status = "pending"
                return {"status": status, "filled": filled}
            except (KeyError, TypeError, ValueError):
                continue
        return None


def minute(stamp):
    return stamp.replace(second=0, microsecond=0)


def signal(bars, now, short, long, owned):
    required = bars[-long:]
    if len(required) < long:
        return None
    expected = [minute(now) - timedelta(minutes=offset) for offset in range(long, 0, -1)]
    if [stamp for stamp, _ in required] != expected:
        return None
    closes = [price for _, price in required]
    rising = sum(closes[-short:]) * long > sum(closes) * short
    if rising and owned == 0:
        return "buy"
    if not rising and owned > 0:
        return "sell"
    return None


class BrokerAutomation:
    def __init__(self, workspace, store, now):
        self.workspace, self.store, self.now = workspace, store, now
        self.operation = threading.Lock()
        self.state = workspace.state.setdefault("broker", {
            "mode": "paper", "symbol": "", "maxOrderKrw": 0, "shortWindow": 5, "longWindow": 20,
            "enabled": False, "orders": [], "lastBar": "",
        })
        self.market = {"status": "idle"}
        self.cached_client = None
        self.market_day = None
        self.cached_bars = (None, [])
        for order in self.state["orders"]:
            if order["status"] == "sending":
                order["status"] = "uncertain"
                self.state["enabled"] = False

    def profile(self, mode):
        return self.store.get(f"kis-{mode}")

    def save_profile(self, mode, profile):
        self.store.set(f"kis-{mode}", profile)

    def client(self, mode):
        profile = self.profile(mode)
        if not profile:
            return None
        if not self.cached_client or self.cached_client.mode != mode or self.cached_client.profile["id"] != profile["id"]:
            self.cached_client = KisClient(mode, profile, self.save_profile)
        return self.cached_client

    def connect(self, payload):
        mode, profile = credentials(payload)
        with self.operation:
            with self.workspace.lock:
                prior = self.profile(mode)
                if self.state["enabled"] and self.state["mode"] == mode:
                    raise ValueError("이 계좌에서 자동매매를 중지한 뒤 연결 정보를 변경하세요.")
                if prior and any(prior[key] != profile[key] for key in ("account", "product")):
                    if self.owned(prior["id"]) or self.working(prior["id"]):
                        raise ValueError("이 연결에 진행 중인 주문 또는 보유 수량이 있습니다.")
                if prior and all(prior[key] == profile[key] for key in ("account", "product")):
                    profile["id"] = prior["id"]
                    if all(prior[key] == profile[key] for key in ("appKey", "appSecret")):
                        profile.update({key: prior[key] for key in ("token", "expires") if key in prior})
                else:
                    profile["id"] = uuid.uuid4().hex
            client = KisClient(mode, profile, lambda *_: None)
            client.validate_account()
            with self.workspace.lock:
                if self.state["enabled"] and self.state["mode"] == mode:
                    raise ValueError("자동매매가 켜져 있어 연결을 바꿀 수 없습니다.")
                self.save_profile(mode, profile)
                self.cached_client = None
                self.market_day = None
                self.cached_bars = (None, [])
                if self.state["mode"] == mode:
                    self.market = {"status": "idle"}

    def owned(self, profile_id):
        return sum(order.get("filled", 0) * (1 if order["side"] == "buy" else -1)
                   for order in self.state["orders"] if order["profile"] == profile_id)

    def working(self, profile_id):
        return next((order for order in reversed(self.state["orders"])
                     if order["profile"] == profile_id and order["status"] in ACTIVE_ORDERS), None)

    def snapshot(self):
        mode = self.state["mode"]
        profiles = {key: profile["account"][-4:] for key in BASE if (profile := self.profile(key))}
        active = self.profile(mode)
        working = self.working(active["id"]) if active else None
        details = {key: value for key, value in self.state.items() if key != "orders"}
        details.update(market=self.market, profiles=profiles, owns=self.owned(active["id"]) if active else 0,
                       activeProfile=active["id"] if active else None,
                       hasUncertain=bool(working and working["status"] == "uncertain"),
                       orders=[{k: v for k, v in order.items() if k != "profile"} for order in self.state["orders"][-20:][::-1]])
        return details

    def update(self, payload):
        with self.workspace.lock:
            mode, symbol = payload.get("mode"), payload.get("symbol")
            maximum = payload.get("maxOrderKrw")
            short, long = payload.get("shortWindow"), payload.get("longWindow")
            if not isinstance(mode, str) or mode not in BASE or not isinstance(symbol, str) or not re.fullmatch(r"[0-9A-Z]{6}", symbol):
                raise ValueError("KIS 계좌 모드와 종목 코드 6자리를 확인하세요.")
            if type(maximum) is not int or not 1 <= maximum <= 10**12:
                raise ValueError("한 주문의 최대 금액을 원 단위로 입력하세요.")
            if type(short) is not int or type(long) is not int or not 2 <= short < long <= 29:
                raise ValueError("이동평균은 단기 2분 이상, 장기 29분 이하로 설정하세요.")
            if self.state["enabled"]:
                raise ValueError("자동매매를 중지한 뒤 주문 설정을 변경하세요.")
            profile = self.profile(self.state["mode"])
            if (mode, symbol) != (self.state["mode"], self.state["symbol"]):
                if profile and (self.owned(profile["id"]) or self.working(profile["id"])):
                    raise ValueError("진행 중인 주문 또는 보유 수량이 있는 동안에는 계좌와 종목을 유지하세요.")
                self.market = {"status": "idle"}
                self.cached_bars = (None, [])
            self.state.update(mode=mode, symbol=symbol, maxOrderKrw=maximum, shortWindow=short, longWindow=long)
            self.workspace.save()

    def set_enabled(self, payload):
        enabled = payload.get("enabled")
        if type(enabled) is not bool:
            raise ValueError("자동매매 켜짐 또는 꺼짐을 선택하세요.")
        with self.workspace.lock:
            if enabled:
                mode = self.state["mode"]
                profile = self.profile(mode)
                if not profile or not self.state["symbol"] or not self.state["maxOrderKrw"]:
                    raise ValueError("KIS 연결과 종목, 주문 한도를 먼저 설정하세요.")
                if (order := self.working(profile["id"])) and order["status"] == "uncertain":
                    raise ValueError("KIS에서 미확인 주문을 확인한 뒤 자동매매를 켜세요.")
                allowed = {key: self.state[key] for key in ("mode", "symbol", "maxOrderKrw")}
                allowed["profile"] = profile["id"]
                if payload.get("confirmed") != allowed:
                    raise ValueError("현재 계좌와 종목, 주문 한도를 확인한 뒤 다시 시작하세요.")
            self.state["enabled"] = enabled
            self.workspace.save()

    def resolve(self, payload):
        with self.operation:
            with self.workspace.lock:
                client = self.client(self.state["mode"])
                order = self.working(client.profile["id"]) if client else None
                if not order or order["status"] != "uncertain":
                    raise ValueError("확인할 미확인 주문이 없습니다.")
            number = payload.get("orderNumber")
            if number == "" and payload.get("confirmedAbsent") is True:
                reconciled = {"status": "not_placed", "filled": 0}
            elif isinstance(number, str) and re.fullmatch(r"[0-9]{1,20}", number):
                reconciled = client.reconcile({**order, "orderNumber": number}, self.now().date())
                if not reconciled:
                    raise ValueError("해당 주문번호에서 같은 종목, 방향, 수량, 단가를 찾지 못했습니다.")
                reconciled["orderNumber"] = number
            else:
                raise ValueError("KIS에서 확인한 주문번호 또는 접수 없음 확인이 필요합니다.")
            with self.workspace.lock:
                order.update(reconciled)
                self.workspace.save()

    def run(self):
        while True:
            try:
                with self.operation:
                    self.tick()
            except (KisUnavailable, KisRejected) as exc:
                with self.workspace.lock:
                    self.market.update(status="error", error=str(exc))
            except Exception:
                with self.workspace.lock:
                    self.market.update(status="error", error="KIS 응답을 처리하지 못했습니다.")
            clock.sleep(POLL_SECONDS)

    def tick(self):
        now = self.now()
        with self.workspace.lock:
            rules = {key: value for key, value in self.state.items() if key != "orders"}
            client = self.client(rules["mode"])
            if not client or not rules["symbol"]:
                return
            profile_id = client.profile["id"]
            working = self.working(profile_id)
        if working and working["status"] == "pending":
            if result := client.reconcile(working, now.date()):
                with self.workspace.lock:
                    if any(working[key] != value for key, value in result.items()):
                        working.update(result)
                        self.workspace.save()
        if now.weekday() >= 5 or not (time(9) <= now.time() < time(15, 20)):
            with self.workspace.lock:
                self.market.update(status="closed", error="")
            return
        if client.mode == "real":
            if not self.market_day or self.market_day[0] != now.date():
                self.market_day = now.date(), client.market_open(now)
            if not self.market_day[1]:
                with self.workspace.lock:
                    self.market.update(status="closed", error="")
                return
        price, at = client.quote(rules["symbol"], now)
        fresh = -timedelta(seconds=3) <= self.now() - at <= MAX_QUOTE_AGE
        with self.workspace.lock:
            if (rules["mode"], rules["symbol"]) != (self.state["mode"], self.state["symbol"]):
                return
            self.market = {"status": "live" if fresh else "stale", "price": price, "at": at.isoformat()}
            if not fresh or not rules["enabled"] or self.working(profile_id):
                return
        current_minute = minute(now)
        cache_key = (rules["mode"], rules["symbol"], current_minute)
        if self.cached_bars[0] != cache_key:
            self.cached_bars = cache_key, client.close_bars(rules["symbol"], now)
        bar = (current_minute - timedelta(minutes=1)).isoformat()
        owned = self.owned(profile_id)
        side = signal(self.cached_bars[1], now, rules["shortWindow"], rules["longWindow"], owned)
        if not side or bar == rules["lastBar"]:
            return
        quantity = rules["maxOrderKrw"] // price
        if side == "sell":
            quantity = min(quantity, owned)
        if quantity <= 0:
            return
        headers = client.headers(client.order_transaction(side))
        with self.workspace.lock:
            keys = ("mode", "symbol", "enabled", "maxOrderKrw", "shortWindow", "longWindow", "lastBar")
            send_at = self.now()
            if any(self.state[key] != rules[key] for key in keys) or self.working(profile_id):
                return
            if send_at - at > MAX_QUOTE_AGE or not (time(9) <= send_at.time() < time(15, 20)):
                return
            order = {"id": uuid.uuid4().hex, "profile": profile_id, "mode": rules["mode"], "symbol": rules["symbol"],
                     "side": side, "price": price, "quantity": quantity, "status": "sending", "filled": 0,
                     "created": send_at.isoformat()}
            self.state["lastBar"] = bar
            self.state["orders"].append(order)
            self.workspace.save()
        try:
            result = client.submit_order(order, headers)
        except KisRejected as exc:
            with self.workspace.lock:
                order.update(status="rejected", error=str(exc))
                self.state["enabled"] = False
                self.workspace.save()
        except Exception:
            with self.workspace.lock:
                order.update(status="uncertain", error="KIS 주문 내역에서 접수 여부를 확인하세요.")
                self.state["enabled"] = False
                self.workspace.save()
        else:
            with self.workspace.lock:
                order.update(status="pending", **result)
                side_label = "매수" if side == "buy" else "매도"
                self.workspace.record("stock", f"KIS {order['symbol']} {side_label} {quantity}주 주문이 접수됐습니다.")
                self.workspace.save()
