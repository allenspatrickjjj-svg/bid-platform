"""种子数据：一个重点示范项目（含完整业务数据）+ 若干历史项目 + 默认演示账号。"""
import os
import secrets

from config import get_settings
from database import SessionLocal, init_db
from models import (
    Project, ScoreItem, Product, ProductSpec, BidTask,
    Inquiry, SchemeModule, CostQuote, BidResult, BidDocument,
    User,
)
from auth import hash_password

STAGES = ["获取招标文件", "招标分析", "评审分析", "投标策略", "产品寻源",
          "产品选型", "方案编制", "成本报价", "文件编制", "内部审核", "正式投标", "开标结果"]


def seed():
    init_db()
    db = SessionLocal()

    if db.query(Project).count() > 0:
        db.close()
        return

    # ============ 重点示范项目 ============
    p1 = Project(
        name="某市智慧城市政务云平台建设项目", project_code="ZB2026-0817",
        tenderer="某市大数据管理局", agency="某省招标代理有限公司",
        budget=1280.0, deadline="2026-09-20 10:00", open_time="2026-09-20 10:30",
        stage="方案编制", status="进行中", risk_level="中", owner="张伟",
        completion=58, estimated_score=85.0, days_left=17,
        description="建设市级政务云平台，包括云计算资源池、政务数据中台、统一运维管理平台与安全保障体系，支撑全市 40 余个部门业务系统上云。",
        scale="新建云资源池 1200 核 vCPU / 4.8TB 内存 / 2.5PB 存储，配套核心网络与安全设备",
    )
    db.add(p1)

    # 评分点
    p1.scores = [
        ScoreItem(category="技术", name="技术方案", requirement="整体技术架构先进、合理，符合等保三级要求", max_score=15, target_score=13.5, current_score=12.0, strategy="突出自主可控云平台架构，引用行业标杆案例", status="进行中"),
        ScoreItem(category="技术", name="技术指标", requirement="核心产品技术参数完全满足并优于招标要求", max_score=12, target_score=11.5, current_score=11.5, strategy="逐项响应并附检测报告", status="已完成"),
        ScoreItem(category="技术", name="自主可控", requirement="关键软硬件自主可控，国产化率不低于 60%", max_score=8, target_score=7.5, current_score=5.0, strategy="补充国产 CPU/OS 适配说明，增加信创案例", status="进行中"),
        ScoreItem(category="技术", name="三化水平", requirement="标准化、模块化、智能化建设水平", max_score=5, target_score=4.5, current_score=4.0, strategy="突出统一标准与智能运维", status="进行中"),
        ScoreItem(category="技术", name="六性要求", requirement="可靠性、可维护性、安全性、可扩展性、兼容性、经济性", max_score=5, target_score=4.5, current_score=3.5, strategy="逐项给出设计指标与承诺", status="进行中"),
        ScoreItem(category="商务", name="售后服务", requirement="7×24 响应、故障 2 小时到场、备件库", max_score=10, target_score=9.5, current_score=3.0, strategy="套用企业售后模板，明确本地服务团队", status="未开始"),
        ScoreItem(category="商务", name="进度安排", requirement="施工组织与进度计划合理可行", max_score=8, target_score=7.5, current_score=6.0, strategy="甘特图+里程碑节点", status="进行中"),
        ScoreItem(category="商务", name="企业业绩", requirement="近三年同类项目业绩", max_score=12, target_score=12, current_score=12, strategy="汇总全部可证明业绩", status="已完成"),
        ScoreItem(category="价格", name="投标报价", requirement="价格评分，最低价与次低价等", max_score=25, target_score=22, current_score=20.5, strategy="测算下浮空间，兼顾毛利", status="进行中"),
    ]

    # 产品
    server = Product(name="云管理服务器", category="服务器", brand="浪潮", model="NF5280M6", manufacturer="浪潮信息", quantity=32, cost_price=6.8, bid_price=8.5, sourcing_status="已选型", compared_count=3)
    switch = Product(name="核心交换机", category="网络设备", brand="华为", model="S12700E", manufacturer="华为技术", quantity=4, cost_price=18.0, bid_price=23.5, sourcing_status="寻源中", compared_count=2)
    firewall = Product(name="下一代防火墙", category="安全设备", brand="深信服", model="AF-2000", manufacturer="深信服科技", quantity=6, cost_price=9.2, bid_price=12.0, sourcing_status="已选型", compared_count=4)
    storage = Product(name="分布式存储", category="存储设备", brand="新华三", model="UniStor X10000", manufacturer="新华三集团", quantity=8, cost_price=22.5, bid_price=29.0, sourcing_status="寻源中", compared_count=2)
    led = Product(name="LED显示屏", category="显示设备", brand="利亚德", model="TXF 系列", manufacturer="利亚德光电", quantity=1, cost_price=0.0, bid_price=0.0, sourcing_status="待寻源", compared_count=0)
    p1.products = [server, switch, firewall, storage, led]

    server.specs = [
        ProductSpec(spec_type="技术", spec_name="CPU", requirement_value="≥ 2 颗 32 核", our_value="2×32 核", match_status="满足"),
        ProductSpec(spec_type="性能", spec_name="内存", requirement_value="≥ 512GB", our_value="1TB", match_status="优于"),
        ProductSpec(spec_type="技术", spec_name="国产化", requirement_value="支持国产 OS", our_value="支持麒麟/统信", match_status="满足"),
    ]
    switch.specs = [
        ProductSpec(spec_type="性能", spec_name="交换容量", requirement_value="≥ 100Tbps", our_value="102.4Tbps", match_status="满足"),
        ProductSpec(spec_type="技术", spec_name="40G 端口", requirement_value="≥ 48 个", our_value="96 个", match_status="优于"),
        ProductSpec(spec_type="功能", spec_name="SDN 支持", requirement_value="支持 VXLAN", our_value="需确认", match_status="需确认"),
    ]

    # 任务清单（项目完成度 = 已完成任务数 / 总任务数，写入后由系统自动汇总）
    p1.tasks = [
        BidTask(name="获取招标文件", assignee="张伟", deadline="09-01", status="已完成"),
        BidTask(name="招标文件 AI 解读", assignee="AI 助手", deadline="09-02", status="已完成"),
        BidTask(name="评审标准拆解", assignee="李娜", deadline="09-03", status="已完成"),
        BidTask(name="投标策略制定", assignee="张伟", deadline="09-04", status="已完成"),
        BidTask(name="产品寻源与比价", assignee="赵磊", deadline="09-06", status="已完成"),
        BidTask(name="产品选型确认", assignee="赵磊", deadline="09-07", status="已完成"),
        BidTask(name="技术指标响应表", assignee="李娜", deadline="09-10", status="已完成"),
        BidTask(name="技术方案编制", assignee="张伟", deadline="09-12", status="进行中"),
        BidTask(name="自主可控说明", assignee="张伟", deadline="09-14", status="进行中"),
        BidTask(name="售后服务方案", assignee="王强", deadline="09-15", status="未开始"),
        BidTask(name="报价测算与复核", assignee="赵磊", deadline="09-16", status="未开始"),
        BidTask(name="文件合稿与最终审核", assignee="项目经理", deadline="09-19", status="未开始"),
    ]

    # 问询函
    p1.inquiries = [
        Inquiry(source="招标文件 P.32 与 P.57", question="存储容量描述前后不一致", understanding="P.32 为 2.5PB，P.57 为 2.0PB", suggested="请明确本项目分布式存储总有效容量按哪个数值执行", status="待发函"),
        Inquiry(source="商务部分 · 资格条件", question="业绩要求年限未明确", understanding="未注明近三年或近五年", suggested="请明确同类业绩的年限范围", status="待确认"),
        Inquiry(source="技术部分 · 授权", question="需提供原厂授权函", understanding="已确认需要", suggested="—", status="已解决"),
    ]

    # 方案模块
    p1.schemes = [
        SchemeModule(name="技术方案", category="技术", progress=80),
        SchemeModule(name="技术指标", category="技术", progress=100),
        SchemeModule(name="自主可控", category="技术", progress=55),
        SchemeModule(name="三化水平", category="技术", progress=70),
        SchemeModule(name="六性要求", category="技术", progress=60),
        SchemeModule(name="售后服务", category="商务", progress=30),
        SchemeModule(name="进度安排", category="商务", progress=75),
    ]

    p1.cost = CostQuote(estimated_cost=786.0, current_quote=962.0, gross_profit=176.0, gross_margin=18.4)

    # ============ 其他项目 ============
    p2 = Project(
        name="某高校校园网络升级改造项目", project_code="ZB2026-0815", tenderer="某大学", agency="某市招标代理公司",
        budget=560.0, deadline="2026-09-15 09:30", stage="产品选型", status="进行中", risk_level="高", owner="李娜",
        completion=55, estimated_score=88.0, days_left=12,
        description="全校园区网升级改造，覆盖教学楼、宿舍区与数据中心。", scale="核心+接入交换设备 300 余台",
    )
    p2.scores = [
        ScoreItem(category="技术", name="技术方案", requirement="网络架构设计合理", max_score=20, target_score=18, current_score=16, strategy="突出 SDN 架构", status="进行中"),
        ScoreItem(category="技术", name="产品指标", requirement="核心交换机指标", max_score=15, target_score=14, current_score=12, strategy="逐项响应", status="进行中"),
        ScoreItem(category="商务", name="售后服务", requirement="本地化服务", max_score=15, target_score=14, current_score=14, strategy="—", status="已完成"),
        ScoreItem(category="价格", name="投标报价", max_score=50, target_score=42, current_score=40, strategy="价格竞争激烈，需下浮", status="进行中"),
    ]

    p3 = Project(
        name="某医院数据中心机房建设项目", project_code="ZB2026-0819", tenderer="某市人民医院", agency="某省招标中心",
        budget=820.0, deadline="2026-09-25 14:00", stage="评审分析", status="进行中", risk_level="低", owner="王强",
        completion=40, estimated_score=90.0, days_left=22,
        description="新建医院数据中心机房，含 UPS、精密空调、动环监控。", scale="机房面积 300㎡",
    )

    p4 = Project(
        name="某区应急指挥中心信息化项目", project_code="ZB2026-0810", tenderer="某区应急管理局", agency="某招标代理",
        budget=410.0, deadline="2026-09-12 09:00", stage="文件编制", status="进行中", risk_level="高", owner="赵磊",
        completion=80, estimated_score=82.5, days_left=9,
        description="应急指挥大厅大屏、会商系统与指挥调度平台。", scale="指挥大厅 1 个",
    )

    # 已结束项目（含中标结果）
    p5 = Project(
        name="某银行灾备中心建设项目", project_code="ZB2026-0701", tenderer="某商业银行", agency="某招标代理",
        budget=1500.0, deadline="2026-07-10 09:00", stage="开标结果", status="中标", risk_level="低", owner="张伟",
        completion=100, estimated_score=91.0, days_left=0,
        description="两地三中心灾备体系建设。", scale="灾备中心 2 个",
    )
    p5.result = BidResult(result="中标", rank=1, bid_amount=1380.0, purchase_unit="某商业银行", agency="某招标代理", score=91.2, reason="技术方案领先，价格合理")

    p6 = Project(
        name="某交通局视频监控改造项目", project_code="ZB2026-0612", tenderer="某市交通局", agency="某省招标公司",
        budget=680.0, deadline="2026-06-20 09:00", stage="开标结果", status="未中标", risk_level="中", owner="李娜",
        completion=100, estimated_score=78.0, days_left=0,
        description="道路视频监控点位改造。", scale="点位 260 个",
    )
    p6.result = BidResult(result="未中标", rank=3, bid_amount=0.0, purchase_unit="某市交通局", agency="某省招标公司", score=78.5, reason="价格偏高，技术响应一般")

    db.add_all([p2, p3, p4, p5, p6])
    db.commit()
    db.close()
    print("种子数据写入完成")


DEFAULT_USERS = [
    {"username": "admin", "name": "管理员", "role": "admin", "title": "系统管理员"},
    {"username": "manager", "name": "张伟", "role": "manager", "title": "投标项目经理"},
    {"username": "member", "name": "李娜", "role": "member", "title": "商务专员"},
]

DEMO_PASSWORD = "123456"


def _resolve_admin_password() -> tuple[str, bool]:
    """生产环境解析管理员初始口令。

    返回 (password, generated)：
      - 设置了 ADMIN_PASSWORD 环境变量 → 使用该口令（generated=False）；
      - 未设置 → 生成一次性随机口令（generated=True），调用方负责在启动日志打印一次。
    """
    injected = get_settings().admin_password.strip()
    if injected:
        return injected, False
    return secrets.token_urlsafe(16), True


def _bootstrap_principals(db, tenant_id, users):
    """为启动账号建立 principal 绑定（幂等，失败不阻断启动）。"""
    from identity_binding import bootstrap_principal
    for u in users:
        try:
            bootstrap_principal(db, user=u, tenant_id=tenant_id)
        except Exception:
            db.rollback()


def ensure_default_users():
    """按运行环境装配启动账号。

    - 开发/演示（APP_ENV 非 prod）：补齐 admin/manager/member 三个演示账号，
      统一口令 123456（测试与本地演示依赖此行为，勿改）。
    - 生产（APP_ENV=prod）：只确保 admin 存在，绝不创建 manager/member 演示账号；
      其初始口令来自 ADMIN_PASSWORD 环境变量，未注入则生成随机口令并在日志打印一次。
    与业务 seed() 解耦，即使已有数据的库也能获得启动账号。
    """
    db = SessionLocal()
    try:
        if get_settings().is_production:
            admin_meta = DEFAULT_USERS[0]
            if not db.query(User).filter(User.username == "admin").first():
                password, generated = _resolve_admin_password()
                db.add(User(
                    username=admin_meta["username"],
                    name=admin_meta["name"],
                    role=admin_meta["role"],
                    title=admin_meta["title"],
                    password_hash=hash_password(password),
                    # 生产：初始口令（注入或一次性生成）均强制首登改密。
                    must_change_password=True,
                ))
                db.commit()
                if generated:
                    # 仅此一次（账号首次创建）打印；重启不会重复。
                    print("=" * 64)
                    print("[安全] 生产环境未设置 ADMIN_PASSWORD，已为 admin 生成一次性口令：")
                    print(f"      用户名: admin")
                    print(f"      初始口令: {password}")
                    print("      请立即记录并用该口令登录、随后修改；本口令不会再次显示。")
                    print("      下次部署建议通过环境变量 ADMIN_PASSWORD 注入。")
                    print("=" * 64)
                else:
                    print("[安全] 生产环境：已用注入的 ADMIN_PASSWORD 创建 admin 账号。")
            return

        # —— 开发 / 演示：保持三个演示账号、统一演示口令（测试基线依赖）——
        from models import LegacyUserMembership, Tenant
        # 确保默认租户存在（身份桥接依赖）
        default_tenant = db.query(Tenant).filter(Tenant.code == "legacy-default-v1").first()
        if not default_tenant:
            default_tenant = Tenant(code="legacy-default-v1", name="Legacy Default Tenant", status="active")
            db.add(default_tenant)
            db.flush()

        for u in DEFAULT_USERS:
            existing = db.query(User).filter(User.username == u["username"]).first()
            if existing:
                user = existing
            else:
                user = User(
                    username=u["username"],
                    name=u["name"],
                    role=u["role"],
                    title=u["title"],
                    password_hash=hash_password(DEMO_PASSWORD),
                )
                db.add(user)
                db.flush()

            # 确保身份桥接存在（LegacyUserMembership）
            membership = db.query(LegacyUserMembership).filter(
                LegacyUserMembership.user_id == user.id
            ).first()
            if not membership:
                db.add(LegacyUserMembership(
                    user_id=user.id,
                    tenant_id=default_tenant.id,
                    role_code="member"
                ))

        db.commit()
        # DASHBOARD-PRINCIPAL-01：为已有租户成员关系建立 principal 绑定，
        # 否则 canonical 端点（dashboard 等）会因 principal=None 提前 403。
        _bootstrap_principals(
            db, default_tenant.id,
            db.query(User).filter(User.username.in_([u["username"] for u in DEFAULT_USERS])).all(),
        )
        if db.query(User).count() == len(DEFAULT_USERS):
            print("默认用户已写入（admin / manager / member，密码 123456）")
    finally:
        db.close()


if __name__ == "__main__":
    seed()
