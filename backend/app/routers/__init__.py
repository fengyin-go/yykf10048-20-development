"""业务路由汇总：专属流程路由先注册，通用资源路由兜底。"""
from __future__ import annotations

from app.routers import handoff, resource

# handoff 含 /api/handoff/locate 等固定路径，必须排在通配的资源路由之前。
ROUTERS = [handoff, resource]
