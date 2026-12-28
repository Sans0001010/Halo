"""Model discovery only. No user prompts, pagination URLs or model-generated requests."""
import http.client
import json
import re
import ssl


def visible(models, catalog):
    ids = set(catalog.get("ids", ()))
    result = dict(updated=catalog.get("updated", 0))
    for kind in ("text", "voice"):
        result[kind] = [item for item in models[kind] if not ids or item["id"] in ids]
    supported = {row["id"] for kind in ("text","voice") for row in models[kind]}
    result["other"] = sorted(ids - supported)
    return result


def fetch(key):
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_default_certs(ssl.Purpose.SERVER_AUTH)
    client = http.client.HTTPSConnection("api.openai.com", timeout=10, context=ctx)
    client.debuglevel = 0
    try:
        client.request("GET", "/v1/models", headers={"Authorization": "Bearer "+key,
                                                   "Accept": "application/json"})
        with client.getresponse() as response:
            if response.status != 200:
                raise ValueError("OpenAI 未返回模型列表，请核对项目的模型读取权限。")
            payload = response.read(2_000_001)
        if len(payload) > 2_000_000:
            raise ValueError("模型目录过大。")
        data = json.loads(payload)
        if data["object"] != "list" or type(data["data"]) is not list or data.get("has_more"):
            raise ValueError("目录不完整。")
        items = {row["id"] for row in data["data"]}
        if (not items or len(items) > 2000 or
                any(not re.fullmatch(r"[a-zA-Z0-9_.:/-]{1,220}", item) for item in items)):
            raise ValueError("目录格式有误。")
        return sorted(items)
    except (OSError, http.client.HTTPException, json.JSONDecodeError, KeyError, TypeError):
        raise ValueError("暂时无法读取 OpenAI 模型列表，保留上一次结果。") from None
    finally:
        client.close()
