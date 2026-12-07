"""业务路由汇总：跨境会签专用路由在前，通用资源路由在后（固定/专用路径优先匹配）。"""
from __future__ import annotations

from app.routers import countersign, resource

# countersign 含 /api/countersign/* 与 /api/data_reporting/{id}/countersign 等
# 显式路径，必须先于 resource 的 /api/{module} 动态路由注册。
ROUTERS = [countersign, resource]
