"""航线预警领域服务：风险评估、升级与趋势分析联动。

风险计算与取证取数已收拢到 ``app.services.evidence``，本服务保留
直接评估与指定观测试算两个入口，评估口径（含低能见度、橙红色等级）
与历史完全一致。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.services.base import BaseModuleService
from app.services.evidence import compute_route_risk, evidence_ledger
from app.store import store


class RouteAlertService(BaseModuleService):
    MODULE = "route_alert"
    ENTITY = "预警单"
    OPERATION_TERM = "确认发布"
    LIST_FIELDS = ["航线编号", "预警类型", "影响航段", "预警等级", "生效时间", "预计解除", "处置状态", "备注说明"]
    REQUIRED_FIELDS = ["航线编号", "预警类型", "影响航段"]
    STATUS_ORDER = ["草稿", "待确认", "已发布", "已解除"]
    ACTION_RULES = {"确认发布": "已发布", "升级预警": "已发布", "解除预警": "已解除"}
    NEGATIVE_ACTIONS = []

    def run_action(self, entry_id: int, action: str, credential_id: str | None = None):
        """预警状态流转后推进取证数据版本，保证后续申请能读到解除结果。"""
        entry, message = super().run_action(entry_id, action)
        if entry is not None:
            evidence_ledger.note_input_change(f"route_alert#{entry_id}:{action}")
        return entry, message

    def assess_route_risk(
        self, route_id: str, observations: list[dict[str, Any]] | None = None
    ) -> dict[str, Any]:
        """根据气象观测数据评估航线风险等级（直接评估入口，输出结构不变）。"""
        if observations is None:
            observations = [
                r for r in store.rows("observation")
                if r.get("status") in ("已审核", "已封存")
            ]
        return compute_route_risk(route_id, observations)

    def trial_assess_route_risk(
        self, route_id: str, observation_ids: list[int] | None = None
    ) -> dict[str, Any]:
        """指定观测试算入口：只产出临时试算凭据，不作为正式受理依据。"""
        record = evidence_ledger.capture_trial(route_id, observation_ids)
        return {
            "route_id": route_id,
            "risk": record["risk"],
            "credential_id": record["credential_id"],
            "kind": record["kind"],
            "data_version": record["data_version"],
        }

    def escalate_alert_level(self, alert_id: int, new_level: str) -> dict[str, Any] | None:
        """升级已有预警等级。"""
        with evidence_ledger.lock:
            alert = self.get_entry(alert_id)
            if alert is None:
                return None
            current = alert.get("预警等级", "")
            if current == new_level:
                return {"id": alert_id, "old_level": current, "new_level": new_level, "changed": False}
            alert["预警等级"] = new_level
            alert["备注说明"] = f"原等级{current}升级为{new_level};{alert.get('备注说明','')}"
            # 同步触发通知
            notif_rows = store.rows("notification")
            next_id = max((int(r.get("id", 0)) for r in notif_rows), default=0) + 1
            notif_rows.append({
                "id": next_id,
                "预警内容": f"航线{alert.get('航线编号','')}预警等级由{current}升级为{new_level}",
                "发布范围": "签派中心",
                "发布渠道": "系统通知",
                "发布时间": datetime.now().strftime("%Y-%m-%d %H:%M"),
                "接收确认": "待确认",
                "撤销条件": "预警解除后撤销",
                "发布状态": "已发布",
                "备注说明": f"升级联动(route_alert#{alert_id})",
                "status": "已发布",
                "pending": False,
                "abnormal": True,
            })
            evidence_ledger.note_input_change(f"route_alert#{alert_id}:升级预警")
        return {"id": alert_id, "old_level": current, "new_level": new_level, "changed": True}

    def batch_risk_assessment(self, route_ids: list[str]) -> list[dict[str, Any]]:
        """对多条航线执行批量风险评估，返回风险排序结果。"""
        results = [self.assess_route_risk(rid) for rid in route_ids]
        level_order = {"红色": 4, "橙色": 3, "黄色": 2, "绿色": 1}
        results.sort(key=lambda x: level_order.get(x["risk_level"], 0), reverse=True)
        return results
