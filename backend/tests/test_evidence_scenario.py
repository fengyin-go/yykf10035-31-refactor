"""R211 场景与回归验证：航段取证收拢后的口径、凭据、并发与签收规则。

直接以领域服务与内存仓库驱动，不依赖 pytest；运行：
    cd backend && .venv/bin/python -I tests/test_evidence_scenario.py
"""
from __future__ import annotations

import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services import SERVICES  # noqa: E402
from app.services.evidence import (  # noqa: E402
    FORMAL,
    TRIAL,
    evidence_ledger,
)
from app.store import store  # noqa: E402

PASS = 0
FAIL = 0


def check(name: str, condition: bool, detail: str = "") -> None:
    global PASS, FAIL
    if condition:
        PASS += 1
        print(f"  ✓ {name}")
    else:
        FAIL += 1
        print(f"  ✗ {name} {detail}")


def section(title: str) -> None:
    print(f"\n== {title} ==")


def add_observation(visibility: str, status: str = "已审核") -> int:
    rows = store.rows("observation")
    next_id = max(int(r["id"]) for r in rows) + 1
    rows.append({
        "id": next_id, "status": status, "pending": False, "abnormal": False,
        "观测站点": "ZBAA", "气温": "20.0", "气压": "1010.0", "能见度": visibility,
        "风速风向": "6.0", "云底高度": "800", "观测时间": "2026-11-30 09:00",
        "备注说明": f"R211验证观测 vis={visibility}",
    })
    return next_id


# ---------------------------------------------------------------- 基线口径
section("基线：风险等级、低能见度与橙红色预警口径不变")
route_svc = SERVICES["route_alert"]
briefing_svc = SERVICES["flight_briefing"]

baseline = route_svc.assess_route_risk("ZBAA-ZSPD")
check("种子数据直接评估仍为绿色", baseline["risk_level"] == "绿色", str(baseline))
check("直接评估输出结构不变",
      set(baseline) == {"route_id", "risk_level", "risk_factors", "total_hits"})

low_obs = [{"能见度": "900", "风速风向": "6", "气温": "20", "气压": "1010"}]
r = route_svc.assess_route_risk("R1", low_obs)
check("能见度900m命中低能见度→黄色", r["risk_level"] == "黄色" and r["risk_factors"] == {"低能见度": 1}, str(r))

boundary = [{"能见度": "1000", "风速风向": "15", "气温": "-20", "气压": "900"}]
r = route_svc.assess_route_risk("R2", boundary)
check("阈值边界(1000m/15m·s/-20℃/900hPa)不命中→绿色", r["total_hits"] == 0, str(r))

multi = [
    {"能见度": "800", "风速风向": "16", "气温": "-25", "气压": "850"},
    {"能见度": "700"},
]
r = route_svc.assess_route_risk("R3", multi)
check("5项命中→红色，橙红色分级口径不变", r["risk_level"] == "红色" and r["total_hits"] == 5, str(r))
r = route_svc.assess_route_risk("R4", multi[:1])
check("3项命中→橙色", r["risk_level"] == "橙色", str(r))

# 旧简报口径：种子数据下气象摘要/运行建议文案与旧实现逐字一致
old_alerts = [dict(a) for a in store.rows("route_alert") if a["status"] == "已发布"]
old_obs = [dict(o) for o in store.rows("observation") if o["status"] in ("已审核", "已封存")]
from app.services.evidence import build_briefing_content  # noqa: E402

content = build_briefing_content(old_obs, old_alerts)
high = [a for a in old_alerts if a["预警等级"] in ("红色", "橙色")]
expect_summary = (
    f"气温{old_obs[-1].get('气温')}℃; 能见度{old_obs[-1].get('能见度')}m; "
    f"相关预警{len(old_alerts)}条"
)
check("气象摘要文案不变", content["weather_summary"] == expect_summary, content["weather_summary"])
check("运行建议橙红色口径不变",
      content["suggestion"] == f"共有{len(high)}条高级别预警，建议谨慎飞行", content["suggestion"])
check("无高级别预警时建议文案不变",
      build_briefing_content([], [])["suggestion"] == "气象条件正常，可正常执飞")

# ---------------------------------------------------------------- 旧简报签收
section("旧简报签收动作不改")
legacy = store.find("flight_briefing", 2)
check("种子简报无取证背书", "取证凭据" not in legacy)
entry, msg = briefing_svc.run_action(2, "签收确认")
check("无凭据旧简报按原口径签收成功", entry is not None and entry["status"] == "已签收", msg)
entry, msg = briefing_svc.run_action(1, "签收确认", "EVT-999")
check("旧简报携带外部凭据签收被拒绝", entry is None, msg)

# ---------------------------------------------------------------- R211 主场景
section("R211：900米观测正式评估 vs 同观测临时试算，试算凭据签收被拒")
obs_id = add_observation("900")
formal_assess = route_svc.assess_route_risk("ZBAA-ZSPD")
check("正式直接评估命中低能见度→黄色",
      formal_assess["risk_level"] == "黄色" and formal_assess["risk_factors"] == {"低能见度": 1},
      str(formal_assess))

trial = route_svc.trial_assess_route_risk("ZBAA-ZSPD", [obs_id])
check("试算凭据独立编号(EVT)", trial["credential_id"].startswith("EVT-"), str(trial))
check("试算标记为trial", trial["kind"] == TRIAL)
check("相同观测等级相同", trial["risk"]["risk_level"] == formal_assess["risk_level"], str(trial))

try:
    route_svc.trial_assess_route_risk("ZBAA-ZSPD", [2])  # id=2 为待审核
    check("未审核观测不得用于试算", False)
except ValueError:
    check("未审核观测不得用于试算", True)

briefing = briefing_svc.generate_from_routes_and_weather(
    "CA2110", "ZBAA-ZSPD", "2026-11-30 12:00", request_id="REQ-R211-01")
formal_cred = briefing["取证凭据"]
check("正式简报带正式凭据(EVF)", formal_cred.startswith("EVF-"), formal_cred)
check("正式简报记录取证版本", briefing["取证版本"] == evidence_ledger.get(formal_cred)["data_version"])
check("正式简报记录风险等级", briefing["风险等级"] == "黄色")
record = evidence_ledger.get(formal_cred)
check("正式凭据类型为formal", record["kind"] == FORMAL)
check("取证快照包含900米观测", any(int(o["id"]) == obs_id for o in record["observations"]))

# 从简报详情页用试算凭据签收 → 拒绝
entry, msg = briefing_svc.run_action(briefing["id"], "签收确认", trial["credential_id"])
check("试算凭据签收正式简报被拒绝", entry is None and "试算" in msg, msg)
# 伪造/不存在凭据
entry, msg = briefing_svc.run_action(briefing["id"], "签收确认", "EVF-404")
check("不存在凭据签收被拒绝", entry is None, msg)
# 不带凭据
entry, msg = briefing_svc.run_action(briefing["id"], "签收确认")
check("正式简报无凭据签收被拒绝", entry is None, msg)
# 正式凭据签收
entry, msg = briefing_svc.run_action(briefing["id"], "签收确认", formal_cred)
check("正式凭据签收成功", entry is not None and entry["status"] == "已签收", msg)
# 重复签收（基类动作仍可执行，但状态已是已签收；这里只确认凭据校验不再拦截已签收之外的东西）
entry, msg = briefing_svc.run_action(briefing["id"], "签收确认", formal_cred)
check("同号凭据再次提交不报错", entry is not None, msg)

# 已签收简报的风险与当时依据保持不变
again = evidence_ledger.get(formal_cred)
check("签收后取证快照不可变", again["risk"] == record["risk"]
      and len(again["observations"]) == len(record["observations"]))
check("简报保留当时风险等级", store.find("flight_briefing", briefing["id"])["风险等级"] == "黄色")

# ---------------------------------------------------------------- 并发与版本
section("R211：正式生成与预警解除并发，同申请只形成一份可签收结果")
version_before = evidence_ledger.data_version
results: list[dict] = []
errors: list[Exception] = []
barrier = threading.Barrier(8)


def worker_generate() -> None:
    try:
        barrier.wait()
        results.append(briefing_svc.generate_from_routes_and_weather(
            "CA2111", "ZBAA-ZUCK", "2026-11-30 13:00", request_id="REQ-R211-02"))
    except Exception as exc:  # noqa: BLE001
        errors.append(exc)


def worker_release(alert_id: int) -> None:
    try:
        barrier.wait()
        SERVICES["route_alert"].run_action(alert_id, "解除预警")
    except Exception as exc:  # noqa: BLE001
        errors.append(exc)


threads = [threading.Thread(target=worker_generate) for _ in range(5)]
threads += [threading.Thread(target=worker_release, args=(1,)),
            threading.Thread(target=worker_release, args=(4,)),
            threading.Thread(target=worker_release, args=(1,))]
for t in threads:
    t.start()
for t in threads:
    t.join()

check("并发过程无异常", not errors, str(errors))
check("5个并发同申请返回同一份简报", len({r["id"] for r in results}) == 1, str([r["id"] for r in results]))
briefing_b = results[0]
same_req_rows = [r for r in store.rows("flight_briefing") if r.get("申请编号") == "REQ-R211-02"]
check("同申请只落库一份简报", len(same_req_rows) == 1)
check("数据版本因解除而推进", evidence_ledger.data_version > version_before)

# 航段取证与建议提交版本一致
rec_b = evidence_ledger.get(briefing_b["取证凭据"])
check("简报取证版本与凭据版本一致", briefing_b["取证版本"] == rec_b["data_version"])
check("建议文本取自同份取证", briefing_b["运行建议"] == rec_b["briefing_content"]["suggestion"])
snapshot_alert_ids = {a["id"] for a in rec_b["active_alerts"]}
check("取证快照与建议依据同源（快照内预警状态均为已发布）",
      all(a["status"] == "已发布" for a in rec_b["active_alerts"]))

# 断线重试：同 request_id 再请求，返回原简报，不新增
retry = briefing_svc.generate_from_routes_and_weather(
    "CA2111", "ZBAA-ZUCK", "2026-11-30 13:00", request_id="REQ-R211-02")
check("断线重试幂等返回原简报", retry["id"] == briefing_b["id"])
check("重试未产生重复行",
      len([r for r in store.rows("flight_briefing") if r.get("申请编号") == "REQ-R211-02"]) == 1)

# 另开新申请：能读到解除结果（活跃预警减少，版本更新）
briefing_c = briefing_svc.generate_from_routes_and_weather(
    "CA2112", "ZBAA-ZUCK", "2026-11-30 14:00", request_id="REQ-R211-03")
rec_c = evidence_ledger.get(briefing_c["取证凭据"])
check("新申请版本号不低于解除后版本", rec_c["data_version"] >= evidence_ledger.data_version)
check("新申请读取到解除结果（快照无已解除预警）",
      all(a["status"] == "已发布" for a in rec_c["active_alerts"])
      and 1 not in {a["id"] for a in rec_c["active_alerts"]}
      and 4 not in {a["id"] for a in rec_c["active_alerts"]})
check("新申请气象摘要预警条数反映解除后状态",
      f"相关预警{len(rec_c['active_alerts'])}条" in briefing_c["气象摘要"], briefing_c["气象摘要"])
check("已生成旧简报依据保持解除前快照",
      snapshot_alert_ids != {a["id"] for a in rec_c["active_alerts"]}
      and {a["id"] for a in rec_b["active_alerts"]} == snapshot_alert_ids)

# 分别核对签收：交叉凭据拒绝，各自正式凭据通过
entry, msg = briefing_svc.run_action(briefing_c["id"], "签收确认", briefing_b["取证凭据"])
check("跨简报凭据签收被拒绝", entry is None, msg)
entry, msg = briefing_svc.run_action(briefing_b["id"], "签收确认", briefing_c["取证凭据"])
check("反向跨简报凭据签收被拒绝", entry is None, msg)
entry, msg = briefing_svc.run_action(briefing_b["id"], "签收确认", briefing_b["取证凭据"])
check("简报B凭自身正式凭据签收", entry is not None and entry["status"] == "已签收", msg)
entry, msg = briefing_svc.run_action(briefing_c["id"], "签收确认", briefing_c["取证凭据"])
check("简报C凭自身正式凭据签收", entry is not None and entry["status"] == "已签收", msg)

# 试算凭据永远进不了正式账
check("试算凭据无简报绑定", evidence_ledger.get(trial["credential_id"])["briefing_id"] is None)
formal_ids = [k for k, v in evidence_ledger._records.items() if v["kind"] == FORMAL]  # noqa: SLF001
trial_ids = [k for k, v in evidence_ledger._records.items() if v["kind"] == TRIAL]  # noqa: SLF001
check("正式/试算凭据分账编号不重叠", set(formal_ids).isdisjoint(trial_ids))

# ---------------------------------------------------------------- 升级联动
section("预警升级推进版本且通知联动不变")
v0 = evidence_ledger.data_version
res = route_svc.escalate_alert_level(3, "橙色")
check("升级返回结构不变", res == {"id": 3, "old_level": "黄色", "new_level": "橙色", "changed": True}, str(res))
check("升级推进数据版本", evidence_ledger.data_version == v0 + 1)
notif = store.rows("notification")[-1]
check("升级联动生成通知", "升级为橙色" in notif["预警内容"], notif["预警内容"])

print(f"\n结果：通过 {PASS} 项，失败 {FAIL} 项")
sys.exit(1 if FAIL else 0)
