"""Async SmartHub / Bidgely API client (stdlib + aiohttp only).

Verified against lumbeeriver.smarthub.coop 2026-12. Auth chain:
  1. prime cookies via GET /ui/
  2. POST /services/oauth/auth/v2 (form: userId, password) -> authorizationToken
  3. GET  /services/secured/bidgely-customer-identification/init-payload
  4. POST {apiUrl}/v2.0/web/wc-session {clientId, encryptedData}
     (requires Origin/Referer headers set to the SmartHub base)
  5. Bidgely usage endpoints with Bearer <wc-session accessToken>
"""
import asyncio
import time
from datetime import datetime, timezone

import aiohttp
from yarl import URL

from .const import BASE, BIDGELY_ACCOUNT_TYPE, BIDGELY_FUEL


class SmartHubException(Exception):
    """Generic SmartHub failure."""


class SmartHubAuthError(SmartHubException):
    """Login/authorization rejected."""


class SmartHub:
    def __init__(self, session: aiohttp.ClientSession, username: str, password: str) -> None:
        self.s = session
        self.username = username
        self.password = password
        self._auth_headers: dict[str, str] | None = None

    async def _get_json(self, url, headers=None, method="GET", data=None, json=None):
        h = {"Accept": "application/json, text/plain, */*", "User-Agent": "Mozilla/5.0"}
        if headers:
            h.update(headers)
        async with self.s.request(method, url, headers=h, data=data, json=json) as r:
            text = await r.text()
            if r.status in (401, 403):
                raise SmartHubAuthError(f"HTTP {r.status} for {url}")
            if r.status >= 400:
                raise SmartHubException(f"HTTP {r.status} for {url}: {text[:200]}")
            if "json" not in (r.headers.get("content-type") or ""):
                # Bidgely's gateway answers junk requests with the SmartHub SPA page
                raise SmartHubException(f"non-JSON response from {url}: {text[:120]}")
            return await r.json()

    async def login(self) -> None:
        try:
            await self.s.get(f"{BASE}/ui/")
        except (aiohttp.ClientError, asyncio.TimeoutError) as err:
            raise SmartHubException(f"cannot reach {BASE}") from err
        xsrf = ""
        cookie = self.s.cookie_jar.filter_cookies(URL(BASE)).get("XSRF-TOKEN")
        if cookie is not None:
            xsrf = cookie.value
        try:
            resp = await self._get_json(
                f"{BASE}/services/oauth/auth/v2",
                headers={
                    "Content-Type": "application/x-www-form-urlencoded",
                    "X-XSRF-TOKEN": xsrf,
                    "CassandraCacheable": "USE_CACHE",
                },
                method="POST",
                data=f"userId={self.username}&password={self.password}",
            )
        except SmartHubAuthError as err:
            raise SmartHubAuthError("login rejected") from err
        token = resp.get("authorizationToken")
        if resp.get("status") != "SUCCESS" or not token:
            raise SmartHubAuthError(str(resp)[:200])
        self._auth_headers = {
            "Authorization": f"Bearer {token}",
            "X-NISC-SMARTHUB-USERNAME": self.username,
        }

    async def _require_login(self):
        if self._auth_headers is None:
            await self.login()
        return self._auth_headers

    async def _bidgely_session(self):
        auth = await self._require_login()
        init = await self._get_json(
            f"{BASE}/services/secured/bidgely-customer-identification/init-payload"
            f"?accountId={self.account_id}&serviceLocationId={self.service_location}"
            f"&fuelType={BIDGELY_FUEL}&accountType={BIDGELY_ACCOUNT_TYPE}",
            headers=auth,
        )
        headers = {
            "Content-Type": "application/json;charset=utf-8",
            "Origin": BASE,
            "Referer": BASE + "/ui/",
        }
        wc = (await self._get_json(
            init["apiUrl"] + "/v2.0/web/wc-session",
            headers=headers,
            method="POST",
            json={"clientId": init["clientId"], "encryptedData": init["payload"]},
        ))["payload"]
        api = init["apiUrl"]
        uid = wc["userProfileDetails"]["userId"]
        bauth = {"Authorization": "Bearer " + wc["tokenDetails"]["accessToken"], **headers}
        return api, uid, bauth

    @staticmethod
    def _native_date(ms):
        if ms is None:
            return None
        return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime("%Y-%m-%d")

    async def _native_usage(self, auth, time_frame, start_ms, end_ms):
        body = {
            "timeFrame": time_frame,
            "userId": self.username,
            "screen": "USAGE_EXPLORER",
            "includeDemand": False,
            "serviceLocationNumber": self.service_location,
            "accountNumber": self.account_id,
            "industries": [BIDGELY_FUEL],
            "startDateTime": start_ms,
            "endDateTime": end_ms,
            "selectedIndustry": BIDGELY_FUEL,
        }
        url = BASE + "/services/secured/utility-usage"
        for _ in range(12):
            result = await self._get_json(
                url,
                headers={**auth, "Content-Type": "application/json", "CassandraCacheable": "USE_CACHE"},
                method="POST",
                json=body,
            )
            if not isinstance(result, dict):
                raise SmartHubException("native usage returned an invalid response")
            status = result.get("status")
            if status == "FAILED":
                raise SmartHubException("native usage request failed")
            if status != "PENDING":
                return result.get("data") or {} if status == "COMPLETE" else result
            url = BASE + "/services/secured/utility-usage/poll"
            await asyncio.sleep(1)
        raise SmartHubException("native usage polling timed out")

    @staticmethod
    def _native_points(payload):
        rows = payload.get(BIDGELY_FUEL, []) if isinstance(payload, dict) else []
        if isinstance(rows, dict):
            rows = list(rows.values())
        for row in rows:
            for series in row.get("series", []):
                points = series.get("data") or []
                if points:
                    return row, points
        return None, []

    async def _native_cycles(self, auth):
        now_ms = int(time.time() * 1000)
        start_ms = now_ms - 800 * 86400 * 1000
        raw = await self._get_json(
            f"{BASE}/services/secured/billing/history?account={self.account_id}&start={start_ms}&end={now_ms}",
            headers=auth,
        )
        if not isinstance(raw, list):
            raise SmartHubException("native billing history returned an invalid response")
        cycles = []
        for item in raw:
            for bill in item.get("billOverviews", []):
                for location in bill.get("serviceLocations", []):
                    if str(location.get("serviceLocation")) != str(self.service_location):
                        continue
                    readings = location.get("readings") or []
                    reading = next(
                        (
                            r for r in readings
                            if r.get("service") == "ELEC"
                            or r.get("serviceSummary", {}).get("industry") == BIDGELY_FUEL
                        ),
                        None,
                    )
                    if reading is None:
                        continue
                    usage = reading.get("billedUsage", reading.get("usage"))
                    start = reading.get("previousReadDate")
                    end = reading.get("presentReadDate")
                    if usage is None or start is None or end is None:
                        continue
                    cycles.append({
                        "intervalStartDateFormatted": self._native_date(start),
                        "intervalEndDateFormatted": self._native_date(end),
                        "consumption": usage,
                        "cost": bill.get("originalBillAmount"),
                        "itemizationDetailsList": [],
                    })
        cycles.sort(key=lambda c: c["intervalStartDateFormatted"])
        return cycles

    async def _native_update(self, auth):
        now_ms = int(time.time() * 1000)
        monthly = await self._native_usage(
            auth, "MONTHLY", now_ms - 800 * 86400 * 1000, now_ms)
        row, points = self._native_points(monthly)
        current_kwh = None
        current_start = None
        if points:
            point = max(points, key=lambda p: p.get("x", 0))
            current_kwh = point.get("y")
            interval = row.get("xToOrderedInterval", {}).get(str(point.get("x")), {}).get("interval", {})
            current_start = self._native_date(interval.get("start"))

        daily_raw = await self._native_usage(
            auth, "DAILY", now_ms - 65 * 86400 * 1000, now_ms)
        _, daily_points = self._native_points(daily_raw)
        daily_map = {}
        for point in daily_points:
            date = self._native_date(point.get("x"))
            if date:
                daily_map[date] = {"date": date, "kwh": point.get("y"), "cost": None}
        daily = sorted(daily_map.values(), key=lambda d: d["date"])[-60:]

        cycles = await self._native_cycles(auth)
        overview = await self._get_json(
            f"{BASE}/services/secured/exposed/customer-overview?email={self.username}", headers=auth)
        account = overview[0]
        recent = cycles[-12:]
        avg_kwh_values = [c["consumption"] for c in recent if c.get("consumption") is not None]
        avg_cost_values = [c["cost"] for c in recent if c.get("cost") is not None]
        projection = {
            "currentConsumption": current_kwh,
            "currentPrice": None,
            "projectionPrice": None,
            "projectionConsumption": None,
            "daysLeft": None,
            "billStartDateFormatted": current_start,
            "billEndDateFormatted": None,
            "averageBillingPrice": sum(avg_cost_values) / len(avg_cost_values) if avg_cost_values else None,
            "averageBillingConsumption": sum(avg_kwh_values) / len(avg_kwh_values) if avg_kwh_values else None,
        }
        return {"cycles": cycles, "daily": daily, "projection": projection, "account": account}

    async def update(self) -> dict:
        auth = await self._require_login()

        accounts = await self._get_json(f"{BASE}/services/secured/accounts?user={self.username}", headers=auth)
        acct = accounts[0]
        self.account_id = acct["account"]
        self.service_location = acct["serviceLocations"][0]

        try:
            api, uid, bauth = await self._bidgely_session()
        except SmartHubAuthError:
            # Bidgely can reject its widget session while SmartHub's native API is healthy.
            return await self._native_update(auth)
        now = int(time.time())
        chart_url = (
            f"{api}/v2.0/dashboard/users/{uid}/usage-chart-details?measurement-type={BIDGELY_FUEL}"
            f"&mode={{mode}}&start={{start}}&end={now}&date-format=DATE_TIME&locale=en_US"
            "&next-bill-cycle={nbi}&show-at-granularity=false&skip-ongoing-cycle={skip}"
        )
        cycles_raw = await self._get_json(
            chart_url.format(mode="year", start=0, nbi="false", skip="true"), headers=bauth)
        cycles = [c for c in cycles_raw["payload"]["usageChartDataList"] if c.get("consumption")]

        # mode=month returns only ONE billing-cycle window per request -> walk back cycles and merge
        daily_map = {}
        windows = [(now - 62 * 86400, now)]  # ongoing cycle
        for c in sorted(cycles, key=lambda c: c["intervalStartDateFormatted"], reverse=True)[:2]:
            s = time.strptime(c["intervalStartDateFormatted"], "%Y-%m-%d")
            e = time.strptime(c["intervalEndDateFormatted"], "%Y-%m-%d")
            windows.append((int(time.mktime(s)), int(time.mktime(e)) + 43200))
        for w_start, w_end in windows:
            raw = await self._get_json(
                chart_url.replace(f"end={now}", f"end={w_end}").format(
                    mode="month", start=w_start, nbi="true", skip="false"),
                headers=bauth)
            for d in raw["payload"]["usageChartDataList"]:
                if d.get("consumption"):
                    daily_map[d["intervalStartDateFormatted"]] = {
                        "date": d["intervalStartDateFormatted"],
                        "kwh": d["consumption"],
                        "cost": d.get("cost"),
                    }
        daily = sorted(daily_map.values(), key=lambda d: d["date"])[-60:]

        proj = await self._get_json(
            f"{api}/2.1/users/{uid}/homes/1/billprojections"
            "?date-format=MONTH_IN_WORDS_SPACE_DAY_COMMA_YEAR&locale=en_US&round=true"
            "&convert-to-kwh=true&skip-if-completed-cycle=true&compute-last-year=false"
            f"&measurementType={BIDGELY_FUEL}",
            headers=bauth,
        )

        overview = await self._get_json(
            f"{BASE}/services/secured/exposed/customer-overview?email={self.username}", headers=auth)
        account = overview[0]

        return {"cycles": cycles, "daily": daily, "projection": proj, "account": account}

    async def validate(self) -> str:
        """Login + fetch display name; used by the config flow."""
        await self.login()
        auth = self._auth_headers
        overview = await self._get_json(
            f"{BASE}/services/secured/exposed/customer-overview?email={self.username}", headers=auth)
        return overview[0].get("customerName") or self.username


def ms_to_date(ms):
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime("%Y-%m-%d")
