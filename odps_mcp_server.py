#!/usr/bin/env python3
"""
阿里云 ODPS (MaxCompute) MCP 服务
使用 pyodps 连接阿里云 ODPS，遵循 MCP (Model Context Protocol) 标准协议。

依赖安装:
  pip install pyodps

环境变量:
  ALIYUN_ACCESS_KEY_ID
  ALIYUN_ACCESS_KEY_SECRET
  ALIYUN_ODPS_PROJECT
  ALIYUN_ODPS_ENDPOINT (可选, 默认 cn-beijing)

运行方式:
  python odps_mcp_server.py
"""

import os
import json
import sys
from typing import Optional


# MCP 协议版本
PROTOCOL_VERSION = "2024-11-05"

# 服务信息
SERVER_INFO = {
    "name": "odps-mcp-server",
    "version": "1.0.0"
}


class ODPSClient:
    """ODPS 客户端封装"""
    
    def __init__(self):
        from odps import ODPS

        self.access_id = os.environ.get('ALIYUN_ACCESS_KEY_ID')
        self.secret = os.environ.get('ALIYUN_ACCESS_KEY_SECRET')
        self.project = os.environ.get('ALIYUN_ODPS_PROJECT')
        self.endpoint = os.environ.get('ALIYUN_ODPS_ENDPOINT', 'http://service.cn-beijing.maxcompute.aliyun.com/api')
        
        if not all([self.access_id, self.secret, self.project]):
            raise ValueError("缺少必要的环境变量: ALIYUN_ACCESS_KEY_ID, ALIYUN_ACCESS_KEY_SECRET, ALIYUN_ODPS_PROJECT")
        
        self.odps = ODPS(
            access_id=self.access_id,
            secret_access_key=self.secret,
            project=self.project,
            endpoint=self.endpoint
        )
    
    def execute_sql(self, sql: str, limit: int = 100):
        """执行 SQL 并返回结果"""
        try:
            with self.odps.execute_sql(sql).open_reader() as reader:
                records = []
                count = 0
                for record in reader:
                    if count >= limit:
                        break
                    records.append(dict(record))
                    count += 1
                return {"success": True, "count": count, "data": records}
        except Exception as e:
            return {"success": False, "error": str(e)}
    
    def list_tables(self, pattern: Optional[str] = None):
        """列出项目中的表"""
        try:
            tables = list(self.odps.list_tables())
            if pattern:
                tables = [t for t in tables if pattern.lower() in t.name.lower()]
            return [t.name for t in tables]
        except Exception as e:
            return {"error": str(e)}
    
    def get_table_schema(self, table_name: str):
        """获取表结构"""
        try:
            table = self.odps.get_table(table_name)
            schema = []
            for col in table.schema.columns:
                schema.append({
                    "name": col.name,
                    "type": str(col.type),
                    "comment": col.comment or ""
                })
            return {"success": True, "table": table_name, "schema": schema}
        except Exception as e:
            return {"success": False, "error": str(e)}


# 全局客户端实例（延迟初始化）
_client = None

def get_client():
    global _client
    if _client is None:
        _client = ODPSClient()
    return _client


# ---- MCP 工具定义 ----

TOOLS = [
    {
        "name": "odps_execute_sql",
        "description": "执行 ODPS SQL 查询并返回结果",
        "inputSchema": {
            "type": "object",
            "properties": {
                "sql": {"type": "string", "description": "要执行的 SQL 语句"},
                "limit": {"type": "number", "description": "返回结果数量限制，默认 100"}
            },
            "required": ["sql"]
        }
    },
    {
        "name": "odps_list_tables",
        "description": "列出 ODPS 项目中的表",
        "inputSchema": {
            "type": "object",
            "properties": {
                "pattern": {"type": "string", "description": "表名过滤模式（可选）"}
            }
        }
    },
    {
        "name": "odps_table_schema",
        "description": "获取表的结构信息",
        "inputSchema": {
            "type": "object",
            "properties": {
                "table_name": {"type": "string", "description": "表名"}
            },
            "required": ["table_name"]
        }
    }
]


def call_tool(tool_name: str, tool_args: dict):
    """调用指定工具并返回结果"""
    client = get_client()

    if tool_name == "odps_execute_sql":
        sql = tool_args.get("sql", "")
        limit = tool_args.get("limit", 100)
        result = client.execute_sql(sql, limit)
    elif tool_name == "odps_list_tables":
        pattern = tool_args.get("pattern")
        result = client.list_tables(pattern)
    elif tool_name == "odps_table_schema":
        table_name = tool_args.get("table_name", "")
        result = client.get_table_schema(table_name)
    else:
        raise ValueError(f"Unknown tool: {tool_name}")

    return {"content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False, indent=2)}]}


# ---- JSON-RPC 响应构造 ----

def make_response(req_id, result: dict) -> dict:
    """构造成功的 JSON-RPC 响应"""
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def make_error(req_id, code: int, message: str) -> dict:
    """构造错误的 JSON-RPC 响应"""
    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}


# ---- 请求处理 ----

def handle_request(request: dict) -> Optional[dict]:
    """处理 MCP JSON-RPC 请求"""
    method = request.get("method")
    params = request.get("params", {})
    req_id = request.get("id")  # 通知类消息可能没有 id

    # ---- 生命周期方法 ----

    if method == "initialize":
        return make_response(req_id, {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {
                "tools": {}
            },
            "serverInfo": SERVER_INFO
        })

    if method == "notifications/initialized":
        # 这是客户端发来的通知，不需要响应
        return None

    if method == "ping":
        return make_response(req_id, {})

    # ---- 工具方法 ----

    if method == "tools/list":
        return make_response(req_id, {"tools": TOOLS})

    if method == "tools/call":
        tool_name = params.get("name")
        tool_args = params.get("arguments", {})
        try:
            result = call_tool(tool_name, tool_args)
            return make_response(req_id, result)
        except ValueError as e:
            return make_error(req_id, -32602, str(e))
        except Exception as e:
            return make_error(req_id, -32603, str(e))

    # 未知方法
    return make_error(req_id, -32601, f"Method not found: {method}")


def main():
    """MCP 服务主循环 - 通过 stdin/stdout 通信"""
    while True:
        try:
            line = sys.stdin.readline()
            if not line:
                break
            
            line = line.strip()
            if not line:
                continue

            request = json.loads(line)
            response = handle_request(request)
            
            # 通知类消息不需要响应
            if response is not None:
                print(json.dumps(response, ensure_ascii=False), flush=True)
        except json.JSONDecodeError:
            # 无效 JSON，发送 parse error
            print(json.dumps(make_error(None, -32700, "Parse error")), flush=True)
        except Exception as e:
            print(json.dumps(make_error(None, -32603, f"Internal error: {e}")), flush=True)


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--test":
        print("ODPS MCP 服务测试模式")
        print(f"协议版本: {PROTOCOL_VERSION}")
        print(f"服务信息: {SERVER_INFO}")
        print(f"环境变量检查:")
        print(f"  ALIYUN_ACCESS_KEY_ID: {'✓ 已设置' if os.environ.get('ALIYUN_ACCESS_KEY_ID') else '✗ 未设置'}")
        print(f"  ALIYUN_ACCESS_KEY_SECRET: {'✓ 已设置' if os.environ.get('ALIYUN_ACCESS_KEY_SECRET') else '✗ 未设置'}")
        print(f"  ALIYUN_ODPS_PROJECT: {'✓ 已设置' if os.environ.get('ALIYUN_ODPS_PROJECT') else '✗ 未设置'}")
        print(f"  ALIYUN_ODPS_ENDPOINT: {os.environ.get('ALIYUN_ODPS_ENDPOINT', '(默认 cn-beijing)')}")
        print(f"可用工具: {[t['name'] for t in TOOLS]}")
    else:
        main()
