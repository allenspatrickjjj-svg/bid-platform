


# TP-01：技术方案章节写入
try:
    from ai.handlers import module_handler  # noqa: F401
except Exception:  # 注册失败不阻断导入，apply 时返回 NOT_SUPPORTED
    pass
