"""航段取证共享服务：收拢航线预警与航班简报对观测、预警的取用与取证处理。

历史上 ``route_alert`` 的风险评估与 ``flight_briefing`` 的简报生成各自
筛选已审核观测和活跃（已发布）预警，阈值与口径分散在两处。本模块把
「取数 → 快照 → 风险计算 → 简报内容 → 凭据登记」收敛为一个入口：

- 观测口径固定为 ``已审核 / 已封存``，预警口径固定为 ``已发布``；
- 风险阈值（低能见度 <1000m、强风 >15m/s、低温 <-20℃、低气压 <900hPa，
  以及黄/橙/红命中数）保持原口径，低能见度与橙红色预警计算不变；
- 每份取证结果带单调数据版本与不可变快照，正式凭据与临时试算凭据分账；
- 正式生成与预警解除共用同一把锁串行化，同一份申请（request_id）
  无论重试或并发多少次，只会形成一份可签收结果。

航线预警服务负责直接评估/试算两个入口的对外形态，航班简报服务负责
简报行的落库与签收状态；航段取证结果本身的生成责任统一在本模块。
"""
from __future__ import annotations

import threading
from typing import Any

from app.store import store

APPROVED_OBS_STATUS = ("已审核", "已封存")
ACTIVE_ALERT_STATUS = "已发布"
HIGH_ALERT_LEVELS = ("红色", "橙色")

FORMAL = "formal"
TRIAL = "trial"


def approved_observations() -> list[dict[str, Any]]:
    """返回当前已审核/已封存观测的快照副本，两个业务入口共用此口径。"""
    return [
        dict(row)
        for row in store.rows("observation")
        if row.get("status") in APPROVED_OBS_STATUS
    ]


def active_route_alerts() -> list[dict[str, Any]]:
    """返回当前活跃（已发布）航线预警的快照副本，两个业务入口共用此口径。"""
    return [
        dict(row)
        for row in store.rows("route_alert")
        if row.get("status") == ACTIVE_ALERT_STATUS
    ]


def compute_route_risk(route_id: str, observations: list[dict[str, Any]]) -> dict[str, Any]:
    """按既有口径计算航线风险等级（纯函数，阈值与原航线预警服务完全一致）。"""
    risks = {
        "低能见度": 0,  # 能见度<1000m
        "强风": 0,       # 风速>15m/s(简化为数值>15)
        "低温": 0,       # 气温<-20℃
        "低气压": 0,     # 气压<900hPa
    }
    for obs in observations:
        try:
            vis = float(obs.get("能见度", 9999))
            if vis < 1000:
                risks["低能见度"] += 1
        except (ValueError, TypeError):
            pass
        try:
            wind = float(obs.get("风速风向", 0))
            if wind > 15:
                risks["强风"] += 1
        except (ValueError, TypeError):
            pass
        try:
            temp = float(obs.get("气温", 0))
            if temp < -20:
                risks["低温"] += 1
        except (ValueError, TypeError):
            pass
        try:
            pressure = float(obs.get("气压", 9999))
            if 0 < pressure < 900:
                risks["低气压"] += 1
        except (ValueError, TypeError):
            pass
    total_hits = sum(risks.values())
    if total_hits >= 5:
        level = "红色"
    elif total_hits >= 3:
        level = "橙色"
    elif total_hits >= 1:
        level = "黄色"
    else:
        level = "绿色"
    return {
        "route_id": route_id,
        "risk_level": level,
        "risk_factors": {k: v for k, v in risks.items() if v > 0},
        "total_hits": total_hits,
    }


def build_briefing_content(
    observations: list[dict[str, Any]], alerts: list[dict[str, Any]]
) -> dict[str, Any]:
    """按既有口径生成气象摘要与运行建议（文案与原简报服务逐字一致）。"""
    latest_obs = observations[-1] if observations else {}
    weather_items = []
    if latest_obs:
        weather_items.append(f"气温{latest_obs.get('气温', 'N/A')}℃")
        weather_items.append(f"能见度{latest_obs.get('能见度', 'N/A')}m")
    weather_items.append(f"相关预警{len(alerts)}条")
    weather_summary = "; ".join(weather_items)
    high_alerts = [a for a in alerts if a.get("预警等级") in HIGH_ALERT_LEVELS]
    suggestion = (
        f"共有{len(high_alerts)}条高级别预警，建议谨慎飞行"
        if high_alerts
        else "气象条件正常，可正常执飞"
    )
    return {
        "weather_summary": weather_summary,
        "suggestion": suggestion,
        "high_alert_count": len(high_alerts),
    }


class EvidenceLedger:
    """航段取证台账：版本化快照、正式/试算凭据与正式申请幂等索引。"""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._data_version = 1
        self._records: dict[str, dict[str, Any]] = {}
        self._formal_seq = 0
        self._trial_seq = 0
        self._request_index: dict[str, str] = {}

    @property
    def lock(self) -> threading.RLock:
        """正式生成、状态流转共用的串行锁；FastAPI 同步接口在线程池中执行。"""
        return self._lock

    @property
    def data_version(self) -> int:
        return self._data_version

    def note_input_change(self, reason: str) -> int:
        """观测审核/封存或预警发布/升级/解除后推进数据版本。"""
        with self._lock:
            self._data_version += 1
            return self._data_version

    def _next_credential_id(self, kind: str) -> str:
        if kind == FORMAL:
            self._formal_seq += 1
            return f"EVF-{self._formal_seq}"
        self._trial_seq += 1
        return f"EVT-{self._trial_seq}"

    def _build_record(
        self, kind: str, route_id: str,
        observations: list[dict[str, Any]],
        alerts: list[dict[str, Any]],
    ) -> dict[str, Any]:
        credential_id = self._next_credential_id(kind)
        record = {
            "credential_id": credential_id,
            "kind": kind,
            "data_version": self._data_version,
            "route_id": route_id,
            "observations": observations,
            "active_alerts": alerts,
            "risk": compute_route_risk(route_id, observations),
            "briefing_content": build_briefing_content(observations, alerts),
            "briefing_id": None,
            "request_id": None,
        }
        self._records[credential_id] = record
        return record

    def capture_formal(self, route_id: str) -> dict[str, Any]:
        """正式取证：抓取当前同版本观测/预警快照并登记正式凭据（调用方持锁）。"""
        observations = approved_observations()
        alerts = active_route_alerts()
        return self._build_record(FORMAL, route_id, observations, alerts)

    def capture_trial(
        self, route_id: str, observation_ids: list[int] | None
    ) -> dict[str, Any]:
        """临时风险试算：可用指定观测替代默认取数，凭据单独编号、永不进入正式账。"""
        with self._lock:
            if observation_ids:
                picked: list[dict[str, Any]] = []
                for obs_id in observation_ids:
                    row = store.find("observation", obs_id)
                    if row is None or row.get("status") not in APPROVED_OBS_STATUS:
                        raise ValueError(
                            f"观测{obs_id}不存在或未通过审核，不能用于试算取证"
                        )
                    picked.append(dict(row))
                observations = picked
            else:
                observations = approved_observations()
            alerts = active_route_alerts()
            return self._build_record(TRIAL, route_id, observations, alerts)

    def bind_briefing(
        self, credential_id: str, briefing_id: int, request_id: str | None
    ) -> None:
        """把正式取证凭据与落库简报、申请号绑定（调用方持锁）。"""
        record = self._records[credential_id]
        record["briefing_id"] = briefing_id
        record["request_id"] = request_id
        if request_id:
            self._request_index[request_id] = credential_id

    def find_request(self, request_id: str) -> dict[str, Any] | None:
        """按申请号找回既有正式取证，供断线重试幂等返回。"""
        credential_id = self._request_index.get(request_id)
        return self._records.get(credential_id) if credential_id else None

    def get(self, credential_id: str) -> dict[str, Any] | None:
        return self._records.get(credential_id)

    def validate_signoff(
        self, credential_id: str | None, briefing_id: int
    ) -> tuple[bool, str]:
        """校验签收凭据：必须是本次正式生成、且与当前简报绑定的正式凭据。"""
        if not credential_id:
            return False, "正式简报签收必须携带本次正式生成的取证凭据"
        record = self._records.get(credential_id)
        if record is None:
            return False, f"取证凭据{credential_id}不存在，不能作为签收依据"
        if record["kind"] != FORMAL:
            return False, "临时风险试算凭据不能冒作正式受理依据，签收已拒绝"
        if record.get("briefing_id") != briefing_id:
            return False, "取证凭据与当前简报不匹配，不能跨简报签收"
        return True, ""


# 进程内单例：与内存仓库同生命周期。
evidence_ledger = EvidenceLedger()
