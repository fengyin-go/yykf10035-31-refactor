"""气象观测领域服务：观测数据采集、异常检测与上游校准触发。"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.services.base import BaseModuleService
from app.services.evidence import evidence_ledger
from app.store import store


class ObservationService(BaseModuleService):
    MODULE = "observation"
    ENTITY = "观测记录"
    OPERATION_TERM = "审核记录"
    LIST_FIELDS = ["观测站点", "气温", "气压", "能见度", "风速风向", "云底高度", "观测时间", "备注说明"]
    REQUIRED_FIELDS = ["观测站点", "气温", "气压"]
    STATUS_ORDER = ["草稿", "待审核", "已审核", "已封存"]
    ACTION_RULES = {"审核记录": "已审核", "标注异常": "草稿", "封存归档": "已封存"}
    NEGATIVE_ACTIONS = ["标注异常"]

    def run_action(self, entry_id: int, action: str, credential_id: str | None = None):
        """观测审核/封存会改变取证取数集合，流转后推进数据版本。"""
        entry, message = super().run_action(entry_id, action)
        if entry is not None:
            evidence_ledger.note_input_change(f"observation#{entry_id}:{action}")
        return entry, message

    def get_observations_by_station(self, station_code: str) -> list[dict[str, Any]]:
        """获取指定站点的所有观测记录，供校准、趋势分析使用。"""
        return [
            row for row in store.rows(self.MODULE)
            if row.get("观测站点") == station_code
        ]

    def detect_anomalies(self, entry_id: int) -> dict[str, Any]:
        """对单条观测记录做异常检测：气温超出[-60,60]℃、气压超出[800,1100]hPa、能见度<0。"""
        entry = self.get_entry(entry_id)
        if entry is None:
            return {"has_anomaly": False, "reasons": [], "entry_id": entry_id}
        reasons: list[str] = []
        try:
            temp = float(entry.get("气温", 0))
            if temp < -60 or temp > 60:
                reasons.append(f"气温{temp}℃超出合理范围[-60,60]")
        except (ValueError, TypeError):
            reasons.append("气温值无法解析")
        try:
            pressure = float(entry.get("气压", 0))
            if pressure < 800 or pressure > 1100:
                reasons.append(f"气压{pressure}hPa超出合理范围[800,1100]")
        except (ValueError, TypeError):
            reasons.append("气压值无法解析")
        try:
            visibility = float(entry.get("能见度", 0))
            if visibility < 0:
                reasons.append(f"能见度{visibility}为负值")
        except (ValueError, TypeError):
            reasons.append("能见度值无法解析")
        return {
            "has_anomaly": len(reasons) > 0,
            "reasons": reasons,
            "entry_id": entry_id,
        }

    def scan_all_anomalies(self) -> list[dict[str, Any]]:
        """扫描所有观测记录，返回异常清单，供质量评估引用。"""
        results = []
        for row in store.rows(self.MODULE):
            anomaly = self.detect_anomalies(row["id"])
            if anomaly["has_anomaly"]:
                results.append(anomaly)
        return results

    def get_obs_stats_for_station(self, station_code: str) -> dict[str, Any]:
        """计算指定站点的观测统计：平均气温、气压、能见度、记录数，供趋势分析和质量评估。"""
        records = self.get_observations_by_station(station_code)
        temps = []
        pressures = []
        visibilities = []
        for r in records:
            try:
                temps.append(float(r.get("气温", 0)))
            except (ValueError, TypeError):
                pass
            try:
                pressures.append(float(r.get("气压", 0)))
            except (ValueError, TypeError):
                pass
            try:
                visibilities.append(float(r.get("能见度", 0)))
            except (ValueError, TypeError):
                pass
        return {
            "station_code": station_code,
            "record_count": len(records),
            "avg_temp": round(sum(temps) / len(temps), 2) if temps else None,
            "avg_pressure": round(sum(pressures) / len(pressures), 2) if pressures else None,
            "avg_visibility": round(sum(visibilities) / len(visibilities), 2) if visibilities else None,
        }

    def tag_for_calibration(self, station_code: str) -> list[dict[str, Any]]:
        """标记需要校准的观测记录（统计偏离超过阈值），返回建议校准清单。"""
        stats = self.get_obs_stats_for_station(station_code)
        needs_cal = []
        for row in self.get_observations_by_station(station_code):
            try:
                temp = float(row.get("气温", 0))
                if stats.get("avg_temp") and abs(temp - stats["avg_temp"]) > 10:
                    needs_cal.append({"entry_id": row["id"], "station": station_code,
                                       "metric": "气温", "value": temp, "avg": stats["avg_temp"]})
            except (ValueError, TypeError):
                pass
            try:
                pressure = float(row.get("气压", 0))
                if stats.get("avg_pressure") and abs(pressure - stats["avg_pressure"]) > 50:
                    needs_cal.append({"entry_id": row["id"], "station": station_code,
                                       "metric": "气压", "value": pressure, "avg": stats["avg_pressure"]})
            except (ValueError, TypeError):
                pass
        return needs_cal