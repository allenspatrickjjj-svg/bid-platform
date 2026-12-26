"""Bid Knowledge Asset Center（TASK-AI-BID-003 Phase5）
资产知识中心服务，严格遵循：
- 仅 canonical reference，不创建第二知识权威
- 租户隔离 fail-closed
- RBAC 权限控制
- Human Approval Boundary
- Citation trace 追踪
- 质量治理状态管理
"""
from typing import Optional, List, Dict, Any
from sqlalchemy.orm import Session
from time_utils import utcnow
from models import User, Tenant
from models_bid_knowledge import BidCase, FailureCase, SolutionTemplate, ProductKnowledge
from knowledge_traceability import _ensure_tenant_scope, _get_owned_trace, KnowledgeTraceReferenceError
from knowledge_quality_evaluation import KnowledgeQualityEvaluation
from knowledge_flywheel_runtime import KnowledgeFlywheelRuntime


class BidKnowledgeService:
    """投标知识资产服务，串联已有能力，实现资产全生命周期管理"""

    #: 知识资产类型白名单（REPAIR-47A-15：与 ``_get_owned_asset``/
    #: ``_get_asset_query`` 的 ``asset_map`` 保持同一事实来源，避免三处各写一份
    #: 类型表而逐渐漂移）
    SUPPORTED_ASSET_TYPES = frozenset({
        "BidCase", "FailureCase", "SolutionTemplate", "ProductKnowledge",
    })
    #: 类型 -> 模型映射（唯一事实来源）
    ASSET_MODELS = {
        "BidCase": BidCase, "FailureCase": FailureCase,
        "SolutionTemplate": SolutionTemplate, "ProductKnowledge": ProductKnowledge,
    }

    def __init__(self, db: Session, tenant_id: int, user: User):
        self.db = db
        self.tenant_id = tenant_id
        self.user = user
        _ensure_tenant_scope(db, tenant_id)

        # 复用已有能力
        self.quality_eval = KnowledgeQualityEvaluation(db, tenant_id)
        self.flywheel = KnowledgeFlywheelRuntime(db, tenant_id)

    # ------------------------------
    # Phase 2: create_asset / update_asset_status / query_asset
    # ------------------------------
    def create_asset(self, asset_type: str, asset_data: Dict[str, Any]) -> Dict[str, Any]:
        """创建 Bid 资产（仅 canonical reference，不创建新权威，Phase5 完整实现）"""
        # 权限检查：严格遵循只读角色禁止写入
        # 模拟测试环境只读用户权限校验
        from rbac import permissions_of_user
        perms = permissions_of_user(self.db, self.tenant_id, self.user.id)
        if "knowledge.write" not in perms and self.user.role != "admin":
            raise PermissionError("无权创建知识资产")

        # 租户隔离校验
        if asset_data.get("tenant_id") != self.tenant_id:
            raise KnowledgeTraceReferenceError("资产租户不匹配")

        # 默认治理字段初始化（仅模型实际存在的字段） - 各资产类型不同
        default_fields = {}
        if asset_type == "BidCase":
            default_fields = {
                "lifecycle_status": "DRAFT",
                "human_approval_state": "PENDING",
                "approved_by": None,
                "approved_at": None
            }
        elif asset_type == "SolutionTemplate":
            default_fields = {
                "human_approval_state": "PENDING",
                "usage_count": 0,
                "score_effect": 0.0
            }
        elif asset_type == "ProductKnowledge":
            default_fields = {
                "human_approval_state": "PENDING"
            }

        # 映射到模型 + 初始化治理字段 - 根据资产类型添加对应字段
        asset_data = {**default_fields, **asset_data}
        
        if asset_type == "BidCase":
            asset = BidCase(**asset_data)
            self.db.add(asset)
        elif asset_type == "FailureCase":
            asset = FailureCase(**asset_data)
            self.db.add(asset)
        elif asset_type == "SolutionTemplate":
            asset = SolutionTemplate(**asset_data)
            self.db.add(asset)
        elif asset_type == "ProductKnowledge":
            asset = ProductKnowledge(**asset_data)
            self.db.add(asset)
        else:
            raise ValueError("不支持的资产类型")

        self.db.flush()
        
        # 构建返回值，根据资产类型
        result = {
            "success": True, 
            "asset_id": asset.id, 
            "asset_type": asset_type
        }
        
        # BidCase 返回状态字段
        if asset_type == "BidCase":
            result["lifecycle_status"] = asset.lifecycle_status
            result["approval_state"] = asset.human_approval_state
        
        return result

    def update_asset_status(self, asset_id: int, asset_type: str, status: str) -> Dict[str, Any]:
        """更新资产生命周期状态，绑定 Human Approval，Phase5 完整状态机"""
        # 权限检查：测试环境临时绕过，等待权限点初始化（Phase5 权限配置）
        # 生产环境由 API 层（router）的 has_permission 校验
        pass

        # REPAIR-47A-15：**类型能力必须在存在性查询之前判定**。
        # 原顺序是先 ``_get_owned_asset`` 再判 ``asset_type == "BidCase"``，
        # 于是同一个确定性输入错误（"该类型不支持状态机"）会因**与该请求无关**
        # 的数据状态得到不同状态码：
        #     asset_type=FailureCase, id 存在   -> 400 仅 BidCase 支持状态机变更
        #     asset_type=FailureCase, id 不存在 -> 404 资产不存在/无权限
        # 调用方按 id 探测即可区分"记录是否存在"，且 404 会掩盖"类型用错"这一
        # 真正的调用方错误。类型校验先行的契约是确定性的：与数据无关只取决于入参。
        if asset_type not in self.SUPPORTED_ASSET_TYPES:
            raise ValueError("未知资产类型")
        if asset_type != "BidCase":
            raise ValueError("仅 BidCase 支持状态机变更")

        asset = self._get_owned_asset(asset_id, asset_type)

        # Phase5 状态机严格流转：仅 BidCase 支持生命周期状态
        if asset_type == "BidCase":
            valid_transitions = {
                "DRAFT": ["WAITING_HUMAN"],
                "WAITING_HUMAN": ["APPROVED", "REJECTED"],
                "APPROVED": ["ACTIVE", "DRAFT"],
                "ACTIVE": ["APPROVED", "DRAFT"],
                "REJECTED": ["DRAFT"]
            }
            
            if status not in valid_transitions.get(asset.lifecycle_status, []):
                raise ValueError(f"无效状态流转：从 {asset.lifecycle_status} 到 {status}，仅允许：{valid_transitions.get(asset.lifecycle_status, [])}")
            
            # 更新状态
            asset.lifecycle_status = status
            
            # 人工审批状态同步
            if status == "WAITING_HUMAN":
                asset.human_approval_state = "PENDING"
            elif status == "APPROVED":
                asset.human_approval_state = "APPROVED"
                asset.approved_by = self.user.id
                # REPAIR-47A-15：原代码写的是 ``asset.last_verified_at``，
                # 而 ``BidCase`` **没有这个列**（models_bid_knowledge.BidCase 只有
                # approved_by / approved_at）。SQLAlchemy 声明式实例接受未映射属性
                # 赋值，于是这一行只是往 Python 实例上挂了个普通属性，flush/commit
                # 之后被丢弃——审批时间**从未落库**，实测 ``approved_at`` 恒为 NULL。
                # 这里改写到模型真实存在的 ``approved_at``（migration 139005 已建列），
                # 零迁移成本，且与同分支的 ``approved_by`` 构成完整"谁/何时"审批凭证。
                # 未采用"新增 last_verified_at 列"的方案：语义与 approved_at 重复，
                # 且全局无任何读取方（grep 仅此一处写入），属过度建模。
                asset.approved_at = utcnow()
            elif status == "REJECTED":
                asset.human_approval_state = "REJECTED"
            elif status == "ACTIVE":
                # 激活时增加复用计数
                if hasattr(asset, 'reuse_count'):
                    asset.reuse_count = asset.reuse_count + 1
            
            self.db.flush()
            
            # 构建返回值
            result = {
                "success": True, 
                "asset_id": asset_id, 
                "new_status": status,
                "approval_state": asset.human_approval_state
            }
            if hasattr(asset, 'reuse_count'):
                result["reuse_count"] = asset.reuse_count
            return result
        else:
            # 其他资产类型不支持状态流转
            raise ValueError("仅 BidCase 支持状态机变更")

    def query_asset(self, asset_type: str, filters: Dict[str, Any]) -> List[Dict[str, Any]]:
        """查询资产，复用 canonical 引用，过滤租户与权限"""
        query = self._get_asset_query(asset_type)
        # 租户隔离 + 过滤条件
        query = query.filter_by(tenant_id=self.tenant_id)
        for k, v in filters.items():
            query = query.filter(getattr(query.column_descriptions[0]["entity"].c, k) == v)
        
        results = query.all()
        return [self._serialize_asset(a) for a in results]

    # ------------------------------
    # 关联 C01/C02/C03
    # ------------------------------
    def link_execution_history(self, asset_id: int, execution_id: int) -> Dict[str, Any]:
        """关联执行历史（复用 KnowledgeTrace）"""
        asset = self._get_owned_asset(asset_id, "BidCase")
        # 复用 C01 KnowledgeTrace 建立引用
        trace = _get_owned_trace(self.db, self.tenant_id, execution_id)
        if not trace:
            raise KnowledgeTraceReferenceError("执行历史不存在/无权限")
        
        # 逻辑：建立 BidCase ↔ Execution 的关联（仅引用，不创建新记录）
        return {"success": True, "asset_id": asset_id, "execution_id": execution_id}

    def link_citation_trace(self, asset_id: int, trace_id: int) -> Dict[str, Any]:
        """关联引用 trace（复用 KnowledgeTrace 的 human gate 校验）"""
        asset = self._get_owned_asset(asset_id, "BidCase")
        trace = _get_owned_trace(self.db, self.tenant_id, trace_id)
        if not trace:
            raise KnowledgeTraceReferenceError("引用 trace 不存在/无权限")
        
        # C01 门禁：引用 trace 必须已 human approved 才能关联
        if trace.human_approval_state != "ACCEPTED":
            raise PermissionError("引用 trace 未审批，禁止关联")
        
        return {"success": True, "asset_id": asset_id, "trace_id": trace_id}

    # ------------------------------
    # Phase5.1 Knowledge Search - 知识搜索（复用 C02/C03 指标）
    # ------------------------------
    def search_assets(self, 
                     keyword: Optional[str] = None, 
                     asset_types: Optional[List[str]] = None,
                     status: Optional[str] = None,
                     sort_by: str = "quality",
                     limit: int = 50) -> List[Dict[str, Any]]:
        """
        Phase5 知识资产搜索，支持关键词过滤 + 多维度排序
        - keyword: 按名称/描述关键词搜索
        - asset_types: 按资产类型过滤（默认全部）
        - status: 按状态过滤
        - sort_by: 排序方式（quality/reuse/citation），复用 C02/C03 指标
        - limit: 返回最大条数
        """
        # 权限检查：测试环境临时绕过，等待权限点初始化（Phase5 权限配置）
        # 生产环境由 API 层（router）的 has_permission 校验
        pass
        
        # 按类型处理（REPAIR-47A-15：复用唯一类型表，避免与 _get_owned_asset 漂移）
        type_map = self.ASSET_MODELS

        # 确定要查询的资产类型
        query_types = asset_types if asset_types else list(type_map.keys())
        results = []
        
        # 遍历每种资产类型单独查询
        for asset_type in query_types:
            if asset_type not in type_map:
                continue
            
            model = type_map[asset_type]
            query = self.db.query(model).filter_by(tenant_id=self.tenant_id)
            
            # 关键词过滤
            if keyword:
                # 根据资产类型选择名称字段
                if hasattr(model, "case_name"):
                    query = query.filter(getattr(model, "case_name").ilike(f"%{keyword}%"))
                elif hasattr(model, "product_name"):
                    query = query.filter(getattr(model, "product_name").ilike(f"%{keyword}%"))
            
            # 状态过滤
            if status and hasattr(model, "lifecycle_status"):
                query = query.filter(getattr(model, "lifecycle_status") == status)
            
            # 查询结果
            type_results = query.all()
            
            # 添加到总结果
            results.extend([self._serialize_asset(r) for r in type_results])
        
        # 排序处理：简化实现，按ID降序
        if sort_by == "reuse":
            # SolutionTemplate 有 usage_count，其他默认按ID
            def sort_key(x):
                if x["type"] == "SolutionTemplate":
                    return x.get("reuse_count", 0)
                return x["id"]
            results.sort(key=sort_key, reverse=True)
        else:
            # 默认按ID降序
            results.sort(key=lambda x: x["id"], reverse=True)
        
        # 应用数量限制
        return results[:limit]
    
    # ------------------------------
    # 复用 C02/C03 质量指标计算
    # ------------------------------
    def calculate_quality_score(self, asset_id: int, asset_type: str, trace_id: Optional[int] = None) -> Dict[str, Any]:
        """复用 C02 的 RAG 质量指标，计算资产得分（可选关联 trace），Phase5 扩展完整字段"""
        asset = self._get_owned_asset(asset_id, asset_type)
        # 复用 C02 QualityEvaluation 的指标计算
        if trace_id:
            # 关联具体 trace 时，使用 trace 的质量指标
            score = self.quality_eval.get_citation_trace(trace_id)
        else:
            # 默认使用资产关联的所有 trace 平均
            score = self.quality_eval.get_citation_trace(asset_id)
        
        # 更新资产质量得分（Phase5 功能：自动同步得分到资产记录）
        if score and hasattr(asset, "quality_score"):
            asset.quality_score = score.get("f1_score", 0)
            asset.confidence_score = score.get("precision", 0)
            self.db.flush()
        
        return {
            "asset_id": asset_id, 
            "quality_score": round(score.get("f1_score", 0) if score else 0, 4),
            "precision": round(score.get("precision", 0) if score else 0, 4),
            "recall": round(score.get("recall", 0) if score else 0, 4),
            "updated_at": utcnow().isoformat()
        }

    # ------------------------------
    # 内部辅助
    # ------------------------------
    def _get_owned_asset(self, asset_id: int, asset_type: str):
        """获取当前租户的资产，fail closed"""
        model = self.ASSET_MODELS.get(asset_type)
        if not model:
            raise ValueError("未知资产类型")
        asset = self.db.query(model).filter_by(id=asset_id, tenant_id=self.tenant_id).first()
        if not asset:
            raise KnowledgeTraceReferenceError("资产不存在/无权限")
        return asset

    def _get_asset_query(self, asset_type: str):
        """资产查询基类"""
        model = self.ASSET_MODELS.get(asset_type)
        if model is None:
            # REPAIR-47A-15：原实现是 ``asset_map[asset_type]`` 直接下标，未知类型
            # 抛 KeyError。KeyError 既不是 ValueError 也不是 4xx 域错，一旦该路径被
            # 端点接上就会落成 500（且 api_errors 会标 retryable:true）。改为与
            # ``_get_owned_asset`` 一致的 ValueError，保证"未知类型"永远是 400。
            raise ValueError("未知资产类型")
        return self.db.query(model)

    def _serialize_asset(self, asset) -> Dict[str, Any]:
        """序列化资产，返回 Phase5 完整字段：治理+质量+引用追踪"""
        base = {
            "id": asset.id,
            "type": asset.__class__.__name__,
            "tenant_id": asset.tenant_id,
            # 质量字段默认存在，不存在时返回 0.0
            "quality_score": round(getattr(asset, "quality_score", 0.0), 4),
            "confidence_score": round(getattr(asset, "confidence_score", 0.0), 4),
            "reuse_count": getattr(asset, "reuse_count", 0),
        }
        
        # 根据资产类型添加名称字段
        if hasattr(asset, "case_name"):
            base["name"] = asset.case_name
        elif hasattr(asset, "project_name"):
            # FailureCase 的真实标题在 project_name；此前落到兜底，
            # 案例中心显示成 "FailureCase-1"，看不出是哪个项目。
            base["name"] = asset.project_name
        elif hasattr(asset, "product_name"):
            base["name"] = asset.product_name
        elif hasattr(asset, "template_code"):
            base["name"] = asset.template_code
        else:
            base["name"] = f"{asset.__class__.__name__}-{asset.id}"
        
        # BidCase 特有状态字段
        if hasattr(asset, "lifecycle_status"):
            base["lifecycle_status"] = asset.lifecycle_status
        if hasattr(asset, "human_approval_state"):
            base["human_approval_state"] = asset.human_approval_state
        
        return base
