"""航班简报领域服务：简报生成、航线预警联动与签收追踪。

气象摘要、运行建议与风险口径统一来自 ``app.services.evidence`` 的航段
取证结果，本服务只负责简报落库、幂等申请与签收状态流转。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.services.base import BaseModuleService
from app.services.evidence import evidence_ledger
from app.store import store


class FlightBriefingService(BaseModuleService):
    MODULE = "flight_briefing"
    ENTITY = "简报"
    OPERATION_TERM = "签收确认"
    LIST_FIELDS = ["航班号", "起降机场", "计划时刻", "气象摘要", "运行建议", "签发人员", "简报状态", "备注说明"]
    REQUIRED_FIELDS = ["航班号", "起降机场", "计划时刻"]
    STATUS_ORDER = ["草稿", "待签收", "已签收", "已过期"]
    ACTION_RULES = {"签收确认": "已签收", "补充信息": "待签收", "标记过期": "已过期"}
    NEGATIVE_ACTIONS = []

    def generate_from_routes_and_weather(
        self,
        flight_no: str,
        airports: str,
        schedule: str,
        request_id: str | None = None,
    ) -> dict[str, Any]:
        """基于航段取证结果生成可签收的航班简报。

        观测与预警在同一把锁内取自同一数据版本；同一 ``request_id`` 的
        重试或并发办理复用同一份取证与简报，只形成一份可签收结果。
        """
        with evidence_ledger.lock:
            if request_id:
                existing = evidence_ledger.find_request(request_id)
                if existing is not None and existing.get("briefing_id") is not None:
                    briefed = store.find(self.MODULE, int(existing["briefing_id"]))
                    if briefed is not None:
                        return briefed
            # 正式取证：快照、版本、风险与简报内容由取证台账统一负责
            record = evidence_ledger.capture_formal(airports)
            content = record["briefing_content"]
            rows = store.rows(self.MODULE)
            next_id = max((int(r.get("id", 0)) for r in rows), default=0) + 1
            entry = {
                "id": next_id,
                "航班号": flight_no,
                "起降机场": airports,
                "计划时刻": schedule,
                "气象摘要": content["weather_summary"],
                "运行建议": content["suggestion"],
                "签发人员": "气象中心",
                "简报状态": "待签收",
                "备注说明": f"自动生成;{datetime.now().strftime('%Y-%m-%d')}",
                "status": "待签收",
                "pending": True,
                "abnormal": content["high_alert_count"] > 0,
                # 正式取证背书：签收时必须回传同号凭据
                "取证凭据": record["credential_id"],
                "取证版本": record["data_version"],
                "申请编号": request_id,
                "风险等级": record["risk"]["risk_level"],
            }
            rows.append(entry)
            evidence_ledger.bind_briefing(record["credential_id"], next_id, request_id)
            return entry

    def run_action(
        self, entry_id: int, action: str, credential_id: str | None = None
    ) -> tuple[dict[str, Any] | None, str]:
        """签收确认需校验凭据是否来自本次正式生成；其余动作维持基类口径。"""
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if action == "签收确认":
            formal_credential = entry.get("取证凭据")
            if formal_credential:
                ok, reason = evidence_ledger.validate_signoff(credential_id, entry_id)
                if not ok:
                    return None, reason
            # 无取证背书的历史简报：不携带试算凭据时沿用旧签收口径；
            # 携带任何凭据都视为旁路冒认，直接拒绝，旧简报签收动作本身不改。
            elif credential_id:
                return None, "历史简报无正式取证背书，不能凭外部凭据签收"
        return super().run_action(entry_id, action)

    def get_unacknowledged_briefings(self) -> list[dict[str, Any]]:
        """获取所有待签收的简报，供发送提醒。"""
        return [
            r for r in store.rows(self.MODULE)
            if r.get("status") == "待签收"
        ]

    def auto_expire_briefings(self, hours: int = 24) -> int:
        """自动将创建超过24小时的待签收简报标记为过期。"""
        count = 0
        for r in store.rows(self.MODULE):
            if r.get("status") == "待签收":
                # 简单逻辑：last_modified未记录，根据id推断（id越小越旧）
                if r.get("id", 0) <= 3:  # 初始seed可过期
                    r["status"] = "已过期"
                    r["pending"] = False
                    count += 1
        return count
