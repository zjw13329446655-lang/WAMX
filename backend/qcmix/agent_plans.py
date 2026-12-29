"""MCP 框架、预设、独立草稿、出片与成片管理入口。"""
from __future__ import annotations

from fastapi import HTTPException
from pydantic import ValidationError

from . import agent_frameworks as fw, agent_outputs as out, agent_packaging as pack

_BINDINGS = {
    "frameworks": (fw.FrameworkQuery, fw.frameworks, "read",
        "分页列出框架。传 framework_id 获取 revision、槽位和候选，指定 slot_id 可单独翻页候选。"),
    "framework_save": (fw.FrameworkSave, fw.framework_save, "edit",
        "按槽位一次搭建或增量编辑框架。新增给 name，修改给 framework_id+revision。"
        "已有槽位和候选用 id，新候选给 media_id 和 letter（默认 a），remove 显式移除。"
        "可用 rule 和 fill_limit 按片段标签、比例自动补入，slot_order 重排全部槽位。"),
    "framework_delete": (fw.FrameworkDelete, fw.framework_delete, "destructive",
        "删除无任务、草稿或绑定引用的框架，保留所有素材。"),
    "presets": (pack.PresetQuery, pack.presets, "read",
        "查询预设版本和绑定。defaults 是完整设置样例，指定 preset_id 查其 profile.settings。"),
    "preset_save": (pack.PresetSave, pack.preset_save, "edit",
        "按 revision 创建、局部更新、绑定、解绑或删除未引用的包装预设。scope 为 global 或框架编号字符串。"),
    "drafts": (out.DraftQuery, out.drafts, "read", "分页获取可编辑草稿，或按 draft_id 读取完整草稿。"),
    "draft_save": (pack.Draft, out.draft_save, "edit",
        "保存独立出片草稿，不启动渲染。修改请传 draft_id、revision 及全部 items，保留其他输入。"),
    "draft_delete": (out.DraftDelete, out.draft_delete, "edit", "按当前 revision 移除独立草稿，保留框架与素材。"),
    "plan_preview": (pack.Preview, out.plan_preview, "read",
        "真实预检。给 items 或 draft_id+revision。条目默认 a 组、9:16、unique 组合去重（每条目每比例独立，"
        "同源同区间只计一次），shortfall 为不重复缺口，overlap 为跨条目重合。默认超量停止，只有用户同意才允许"
        " repeat_after_exhaustion。先应用统一预设，再应用单框架预设，最后条目包装覆盖。15 分钟内可提交。"),
    "task_submit": (out.Submit, out._submit, "render",
        "按未阻塞的 plan_id 在当前 WAMX 默认输出目录直接出片。返回 task_id。同一计划只入队一次。"),
    "tasks": (out.TaskQuery, out.task_query, "read",
        "按 task_id 查询进度或分页列出任务。done 是处理条数，result_count 是当前成片数。"),
    "task_cancel": (out.Task, out.task_cancel, "render", "取消排队或进行中的任务，保留已完成的成片。"),
    "task_retry": (out.Task, out._submit, "render",
        "按原计划重试失败、部分完成或中断的未成功条目，返回新任务编号。若再次失败，请使用新任务编号。"),
    "results": (out.Results, out.results, "read",
        "分页列出任务成片，with_segments 获取实际选片和时间。仅授权原文件时返回路径。"),
    "results_manage": (out.Manage, out.results_manage, "results",
        "当前默认输出位置内批量改名、回传素材库或导出清单。改名支持 prefix、find、replace。"
        "回传立即返回 job_id，可用 library_job 查询。"),
    "results_remove": (out.Remove, out.results_manage, "destructive",
        "只移除指定成片记录及其封面、剪辑记录，始终保留成片文件。"),
}


def _schema(model):
    schema = model.model_json_schema()
    defs = schema.pop("$defs", {})

    def compact(node):
        if isinstance(node, list):
            return [compact(x) for x in node]
        if not isinstance(node, dict):
            return node
        if "$ref" in node:
            return compact(defs[node["$ref"].split("/")[-1]])
        if "anyOf" in node and node.get("default", True) is None:
            choices = [c for c in node["anyOf"] if c.get("type") != "null"]
            if len(choices) == 1:
                node = {**node, **choices[0]}
                del node["anyOf"]
                return compact(node)
        return {k: compact(v) for k, v in node.items() if k != "title" and v is not None}
    return compact(schema)


TOOLS = {name: (description, _schema(model), permission)
         for name, (model, _, permission, description) in _BINDINGS.items()}


def call(name, args, ctx):
    model, handle, permission, _ = _BINDINGS[name]
    if permission not in ctx["permissions"]:
        raise HTTPException(403, "请先在 WAMX 授予此操作的权限")
    try:
        return handle(model.model_validate(args), ctx)
    except ValidationError as exc:
        first = exc.errors(include_input=False)[0]
        field = ".".join(map(str, first["loc"]))
        raise HTTPException(400, f"请检查参数 {field}（{first['type']}）") from None
