"""跨模块业务操作接口：串联多个领域服务的组合业务操作。"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException

from app.services import SERVICES

router = APIRouter(prefix="/api/cross", tags=["跨模块操作"])


@router.post("/quality/batch-evaluate")
def batch_quality_evaluate() -> dict:
    """全站点质量评估+自动触发预警。链路：observation→calibration→quality→notification"""
    quality_svc = SERVICES["quality"]
    result = quality_svc.batch_evaluate_and_alert()
    return {"ok": True, "data": result}


@router.get("/quality/report")
def quality_report() -> dict:
    """生成全站点质量报告（按得分排序）。"""
    quality_svc = SERVICES["quality"]
    report = quality_svc.generate_quality_report()
    return {"ok": True, "report": report}


@router.post("/observation/{entry_id}/detect-anomaly")
def detect_observation_anomaly(entry_id: int) -> dict:
    """对单条观测记录做异常检测。"""
    obs_svc = SERVICES["observation"]
    result = obs_svc.detect_anomalies(entry_id)
    return {"ok": True, "data": result}


@router.get("/observation/anomalies")
def list_all_anomalies() -> dict:
    """扫描所有观测记录的异常清单。"""
    obs_svc = SERVICES["observation"]
    anomalies = obs_svc.scan_all_anomalies()
    return {"ok": True, "anomalies": anomalies, "total": len(anomalies)}


@router.post("/calibration/by-station/{station_code}/{field_name}")
def calibrate_observation_field(station_code: str, field_name: str, raw_value: float, method: str = "偏移修正") -> dict:
    """对观测数据的特定字段执行校准。"""
    cal_svc = SERVICES["calibration"]
    result = cal_svc.calibrate_observation_field(station_code, field_name, raw_value, method)
    return {"ok": True, "data": result}


@router.get("/calibration/drift/{instrument_id}")
def compute_instrument_drift(instrument_id: str) -> dict:
    """计算仪器漂移。"""
    cal_svc = SERVICES["calibration"]
    result = cal_svc.compute_drift(instrument_id)
    return {"ok": True, "data": result}


@router.get("/calibration/suggestions")
def get_recalibration_suggestions() -> dict:
    """获取需要重新校准的仪器建议。"""
    cal_svc = SERVICES["calibration"]
    suggestions = cal_svc.suggest_recalibration()
    return {"ok": True, "suggestions": suggestions}


@router.post("/route-alert/assess/{route_id}")
def assess_route_risk(route_id: str) -> dict:
    """评估航线风险等级（直接评估入口）。"""
    route_svc = SERVICES["route_alert"]
    result = route_svc.assess_route_risk(route_id)
    return {"ok": True, "data": result}


@router.post("/route-alert/trial-assess/{route_id}")
def trial_assess_route_risk(
    route_id: str, observation_ids: list[int] | None = None
) -> dict:
    """指定观测试算入口：只形成临时试算凭据，不得作为正式签收依据。"""
    route_svc = SERVICES["route_alert"]
    try:
        result = route_svc.trial_assess_route_risk(route_id, observation_ids)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, "data": result}


@router.post("/route-alert/{alert_id}/escalate")
def escalate_route_alert(alert_id: int, new_level: str) -> dict:
    """升级航线预警等级。"""
    route_svc = SERVICES["route_alert"]
    result = route_svc.escalate_alert_level(alert_id, new_level)
    if result is None:
        raise HTTPException(status_code=404, detail="预警单不存在")
    return {"ok": True, "data": result}


@router.post("/route-alert/batch-assess")
def batch_assess_routes(route_ids: list[str]) -> dict:
    """批量评估多条航线风险。"""
    route_svc = SERVICES["route_alert"]
    results = route_svc.batch_risk_assessment(route_ids)
    return {"ok": True, "data": results}


@router.get("/trend/{station_code}/{metric}")
def analyze_station_trend(station_code: str, metric: str = "气温") -> dict:
    """分析站点指标趋势。"""
    trend_svc = SERVICES["trend_analysis"]
    result = trend_svc.analyze_observation_trend(station_code, metric)
    return {"ok": True, "data": result}


@router.post("/trend/predict/{station_code}")
def predict_deterioration(station_code: str) -> dict:
    """预测站点气象恶化风险。"""
    trend_svc = SERVICES["trend_analysis"]
    result = trend_svc.predict_deterioration(station_code)
    return {"ok": True, "data": result}


@router.post("/trend/batch")
def batch_trend_analysis() -> dict:
    """批量分析所有站点趋势。"""
    trend_svc = SERVICES["trend_analysis"]
    results = trend_svc.batch_station_trends()
    return {"ok": True, "data": results}


@router.post("/notification/broadcast")
def broadcast_notification(content: str, scope: str, channels: list[str] | None = None) -> dict:
    """多渠道广播预警通知。"""
    notif_svc = SERVICES["notification"]
    result = notif_svc.broadcast_to_channels(content, scope, channels)
    return {"ok": True, "data": result}


@router.post("/notification/from-route-alert/{alert_id}")
def notify_from_route_alert(alert_id: int) -> dict:
    """从航线预警生成通知。链路：route_alert→notification"""
    notif_svc = SERVICES["notification"]
    result = notif_svc.generate_from_route_alert(alert_id)
    if result is None:
        raise HTTPException(status_code=404, detail="航线预警不存在或未发布")
    return {"ok": True, "data": result}


@router.post("/cross-audit/calibration/{station_code}")
def cross_validate_calibration(station_code: str) -> dict:
    """交叉验证校准结果。链路：observation+calibration→com_audit"""
    audit_svc = SERVICES["com_audit"]
    result = audit_svc.cross_validate_calibration(station_code)
    return {"ok": True, "data": result}


@router.get("/cross-audit/quality-consistency")
def audit_quality_consistency() -> dict:
    """审计质量评估一致性。"""
    audit_svc = SERVICES["com_audit"]
    result = audit_svc.audit_quality_consistency()
    return {"ok": True, "data": result}


@router.post("/archive/observations/{station_code}")
def archive_observations(station_code: str) -> dict:
    """归档已封存的观测记录。链路：observation→archive"""
    archive_svc = SERVICES["archive"]
    result = archive_svc.archive_observation_records(station_code)
    return {"ok": True, "archived_count": len(result), "data": result}


@router.post("/archive/quality-reports")
def archive_quality_reports() -> dict:
    """归档已签认的质量评估报告。链路：quality→archive"""
    archive_svc = SERVICES["archive"]
    result = archive_svc.archive_quality_reports()
    return {"ok": True, "archived_count": len(result), "data": result}


@router.post("/incident/{incident_id}/link-shift/{shift_date}")
def link_incident_to_shift(incident_id: int, shift_date: str) -> dict:
    """将特情关联到值班日志。链路：incident→shift_log"""
    incident_svc = SERVICES["incident"]
    result = incident_svc.link_to_shift_log(incident_id, shift_date)
    if result is None:
        raise HTTPException(status_code=404, detail="特情记录不存在")
    return {"ok": True, "data": result}


@router.get("/shift-log/anomalies/{shift_date}")
def get_shift_anomaly_summary(shift_date: str) -> dict:
    """获取值班异常汇总（含同日特情）。"""
    shift_svc = SERVICES["shift_log"]
    result = shift_svc.get_shift_anomaly_summary(shift_date)
    return {"ok": True, "data": result}


@router.post("/sync/observation-to-calibration/{station_code}")
def sync_obs_to_calibration(station_code: str) -> dict:
    """从观测数据同步触发校准。链路：observation→data_sync→calibration"""
    sync_svc = SERVICES["data_sync"]
    result = sync_svc.sync_observation_to_calibration(station_code)
    return {"ok": True, "data": result}


@router.post("/report/from-routes")
def generate_report_from_routes(route_ids: list[str]) -> dict:
    """基于航线生成汇总气象报告。"""
    report_svc = SERVICES["report"]
    result = report_svc.generate_from_routes(route_ids)
    return {"ok": True, "data": result}


@router.post("/briefing/generate")
def generate_flight_briefing(
    flight_no: str,
    airports: str,
    schedule: str,
    request_id: str | None = None,
) -> dict:
    """基于航段取证结果生成可签收简报。链路：observation+route_alert→evidence→flight_briefing。

    同一 request_id 的重试/并发请求幂等返回同一份简报，只会形成一份可签收结果。
    """
    briefing_svc = SERVICES["flight_briefing"]
    result = briefing_svc.generate_from_routes_and_weather(
        flight_no, airports, schedule, request_id)
    return {"ok": True, "data": result}


@router.get("/briefing/evidence/{credential_id}")
def get_briefing_evidence(credential_id: str) -> dict:
    """查看取证凭据详情：版本、快照观测、活跃预警与当时风险/建议依据。"""
    from app.services.evidence import evidence_ledger

    record = evidence_ledger.get(credential_id)
    if record is None:
        raise HTTPException(status_code=404, detail="取证凭据不存在")
    return {"ok": True, "data": record}


@router.post("/capacity/auto-schedule")
def auto_schedule_maintenance() -> dict:
    """自动为到期设备安排保养。"""
    capacity_svc = SERVICES["capacity"]
    result = capacity_svc.auto_schedule_maintenance()
    return {"ok": True, "scheduled_count": len(result), "data": result}


@router.get("/instrument/calibration-due")
def scan_calibration_due_instruments() -> dict:
    """扫描需要送检的仪器。"""
    instrument_svc = SERVICES["instrument"]
    results = instrument_svc.scan_calibration_due_instruments()
    return {"ok": True, "due_count": len(results), "data": results}


@router.post("/integration/{integration_id}/trigger-sync")
def trigger_integration_sync(integration_id: int) -> dict:
    """对已上线集成触发一次数据同步。链路：integration→data_sync"""
    int_svc = SERVICES["integration"]
    result = int_svc.trigger_sync_for_integration(integration_id)
    return {"ok": True, "data": result}


@router.post("/review-cycle/from-quality/{period}")
def generate_review_from_quality(period: str) -> dict:
    """从质量评估数据生成周期复盘。链路：quality→review_cycle"""
    review_svc = SERVICES["review_cycle"]
    result = review_svc.generate_from_quality_data(period)
    return {"ok": True, "data": result}


@router.post("/regulation/from-review/{review_cycle_id}")
def generate_regulation_from_review(review_cycle_id: int, regulation_name: str) -> dict:
    """从周期复盘生成手册修订。链路：review_cycle→regulation"""
    reg_svc = SERVICES["regulation"]
    result = reg_svc.generate_from_review_findings(review_cycle_id, regulation_name)
    if result is None:
        raise HTTPException(status_code=404, detail="复盘记录不存在")
    return {"ok": True, "data": result}


@router.post("/review-cycle/batch/{period}")
def batch_review_cycle(period: str) -> dict:
    """批量周期复盘。链路：quality→review_cycle→regulation"""
    review_svc = SERVICES["review_cycle"]
    results = review_svc.batch_review_cycle(period)
    return {"ok": True, "data": results}


@router.post("/training/auto-retrain")
def auto_schedule_retraining() -> dict:
    """自动安排重修培训。"""
    training_svc = SERVICES["training"]
    results = training_svc.auto_schedule_retraining()
    return {"ok": True, "scheduled_count": len(results), "data": results}


@router.get("/station/active")
def get_active_stations() -> dict:
    """获取活跃站点列表。"""
    station_svc = SERVICES["station"]
    stations = station_svc.get_active_stations()
    return {"ok": True, "stations": stations, "count": len(stations)}


@router.get("/sync/consistency")
def check_sync_consistency() -> dict:
    """检查数据同步一致性。"""
    sync_svc = SERVICES["data_sync"]
    return {"ok": True, "data": sync_svc.check_sync_consistency()}


@router.get("/incident/resolved-for-archive")
def get_resolved_incidents() -> dict:
    """获取已复盘特情供归档。"""
    incident_svc = SERVICES["incident"]
    results = incident_svc.get_resolved_incidents_for_archive()
    return {"ok": True, "count": len(results), "data": results}


@router.get("/briefing/unacknowledged")
def get_unacknowledged_briefings() -> dict:
    """获取待签收简报。"""
    briefing_svc = SERVICES["flight_briefing"]
    results = briefing_svc.get_unacknowledged_briefings()
    return {"ok": True, "count": len(results), "data": results}


@router.get("/notification/active")
def get_active_notifications() -> dict:
    """获取活跃预警。"""
    notif_svc = SERVICES["notification"]
    results = notif_svc.get_active_alerts()
    return {"ok": True, "count": len(results), "data": results}