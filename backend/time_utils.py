"""UTC 时间助手（V1.0-41 债务3清偿：全仓 datetime.utcnow() 弃用警告）。

背景
----
Python 3.12+ 弃用 ``datetime.utcnow()``，CI Strict test 以 ``-W error``
运行，全仓 utcnow 调用被升级为异常（204 failed / 8 errors，Strict test
自 V1.0-40 修复 Full regression 后首次执行才暴露，属存量债务）。

语义承诺（关键设计决策）
------------------------
``utcnow()`` 返回 **naive UTC**（无 tzinfo），与全仓既有语义完全一致：

- 不改变 DB 存储格式：SQLite / PostgreSQL 的 ``DateTime`` 列均存 naive UTC
  字符串，无需数据迁移、无 schema 变更；
- 不破坏既有 naive 时间戳的减法/比较：aware 与 naive 混用会抛
  ``TypeError``，本助手从根源上避免该风险；
- 不改变 API 序列化输出：``isoformat()`` 不含 ``+00:00`` 后缀，前端解析
  行为不变。

即：本模块只消除「弃用告警」这一债务，**不做** naive→aware 的时区语义
现代化（那属于独立的重构范围，需单独的架构决策与数据迁移）。

用法
----
.. code-block:: python

    from time_utils import utcnow

    task.created_at = utcnow()          # 直接调用
    elapsed = (utcnow() - start).total_seconds()

ORM 列默认值（SQLAlchemy 接受任意可调用对象）：

.. code-block:: python

    created_at = Column(DateTime, default=utcnow, onupdate=utcnow)

红线：全仓禁止再出现 ``datetime.utcnow()`` / ``datetime.datetime.utcnow()``
（含 ``default=`` / ``onupdate=`` / ``default_factory=`` 可调用引用）。
"""
from datetime import datetime, timezone


def utcnow() -> datetime:
    """当前 UTC 时间，naive（无 tzinfo）——非弃用的 ``datetime.utcnow()`` 等价物。"""
    return datetime.now(timezone.utc).replace(tzinfo=None)
