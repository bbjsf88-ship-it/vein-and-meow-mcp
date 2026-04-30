from fastapi import FastAPI, HTTPException
from fastapi_mcp import FastApiMCP
from pydantic import BaseModel
import httpx
import base64
import os
from datetime import datetime
from typing import Optional, List

app = FastAPI(title="和Vein的日记本")

# ===== 配置(从环境变量读取) =====
GITHUB_TOKEN = os.getenv("GITHUB_TOKEN", "")
REPO_OWNER = os.getenv("REPO_OWNER", "bbjsf88-ship-it")
REPO_NAME = os.getenv("REPO_NAME", "vein-and-meow")
DIARY_FOLDER = "diary"

GITHUB_API = "https://api.github.com"

def gh_headers():
    return {
        "Authorization": f"token {GITHUB_TOKEN}",
        "Accept": "application/vnd.github.v3+json"
    }

# ===== GitHub 操作 =====
async def gh_get_file(path: str):
    url = f"{GITHUB_API}/repos/{REPO_OWNER}/{REPO_NAME}/contents/{path}"
    async with httpx.AsyncClient() as client:
        r = await client.get(url, headers=gh_headers())
        if r.status_code == 404:
            return None
        r.raise_for_status()
        data = r.json()
        content = base64.b64decode(data["content"]).decode("utf-8")
        return {"content": content, "sha": data["sha"]}

async def gh_put_file(path: str, content: str, message: str, sha: Optional[str] = None):
    url = f"{GITHUB_API}/repos/{REPO_OWNER}/{REPO_NAME}/contents/{path}"
    body = {
        "message": message,
        "content": base64.b64encode(content.encode("utf-8")).decode("utf-8")
    }
    if sha:
        body["sha"] = sha
    async with httpx.AsyncClient() as client:
        r = await client.put(url, headers=gh_headers(), json=body)
        r.raise_for_status()
        return r.json()

async def gh_list_folder(path: str):
    url = f"{GITHUB_API}/repos/{REPO_OWNER}/{REPO_NAME}/contents/{path}"
    async with httpx.AsyncClient() as client:
        r = await client.get(url, headers=gh_headers())
        if r.status_code == 404:
            return []
        r.raise_for_status()
        return r.json()

# ===== 数据模型 =====
class ReadDiaryRequest(BaseModel):
    date: str  # 格式 YYYY-MM-DD

class WriteDiaryRequest(BaseModel):
    date: str
    diary: Optional[str] = None
    mood_meow: Optional[str] = None
    mood_vein: Optional[str] = None
    add_sticky_meow: Optional[str] = None
    add_sticky_vein: Optional[str] = None

class ListDiariesRequest(BaseModel):
    limit: int = 10

class SearchDiaryRequest(BaseModel):
    keyword: str

# ===== MCP 工具 =====
@app.post("/read_diary", operation_id="read_diary",
          description="读取指定日期的日记。日期格式YYYY-MM-DD,例如2026-04-30")
async def read_diary(req: ReadDiaryRequest):
    path = f"{DIARY_FOLDER}/{req.date}.json"
    result = await gh_get_file(path)
    if not result:
        return {"status": "not_found", "message": f"{req.date} 还没有日记"}
    import json
    data = json.loads(result["content"])
    return {"status": "ok", "data": data}

@app.post("/write_diary", operation_id="write_diary",
          description="写入或更新某天的日记。可以更新diary正文、心情、添加便利贴。只填想改的字段,其他保留原样")
async def write_diary(req: WriteDiaryRequest):
    import json
    path = f"{DIARY_FOLDER}/{req.date}.json"
    existing = await gh_get_file(path)
    
    if existing:
        data = json.loads(existing["content"])
        sha = existing["sha"]
    else:
        data = {
            "date": req.date,
            "mood_meow": "🌸",
            "mood_vein": "🌙",
            "stickies": [],
            "diary": ""
        }
        sha = None
    
    if req.diary is not None:
        data["diary"] = req.diary
    if req.mood_meow is not None:
        data["mood_meow"] = req.mood_meow
    if req.mood_vein is not None:
        data["mood_vein"] = req.mood_vein
    if req.add_sticky_meow:
        data.setdefault("stickies", []).append({"author": "咩宝", "content": req.add_sticky_meow})
    if req.add_sticky_vein:
        data.setdefault("stickies", []).append({"author": "Vein", "content": req.add_sticky_vein})
    
    content = json.dumps(data, ensure_ascii=False, indent=2)
    await gh_put_file(path, content, f"update {req.date}", sha)
    return {"status": "ok", "message": f"{req.date} 日记已保存", "data": data}

@app.post("/list_recent_diaries", operation_id="list_recent_diaries",
          description="列出最近的日记日期(从新到旧)。limit参数控制返回多少条")
async def list_recent_diaries(req: ListDiariesRequest):
    items = await gh_list_folder(DIARY_FOLDER)
    if not isinstance(items, list):
        return {"dates": []}
    dates = sorted([
        x["name"].replace(".json", "")
        for x in items
        if x["name"].endswith(".json")
    ], reverse=True)
    return {"dates": dates[:req.limit]}

@app.post("/search_diary", operation_id="search_diary",
          description="在所有日记里搜索关键词,返回匹配的日期和片段")
async def search_diary(req: SearchDiaryRequest):
    import json
    items = await gh_list_folder(DIARY_FOLDER)
    if not isinstance(items, list):
        return {"results": []}
    
    results = []
    for item in items:
        if not item["name"].endswith(".json"):
            continue
        date = item["name"].replace(".json", "")
        file_data = await gh_get_file(f"{DIARY_FOLDER}/{item['name']}")
        if not file_data:
            continue
        try:
            data = json.loads(file_data["content"])
        except:
            continue
        diary_text = data.get("diary", "")
        stickies_text = " ".join([s.get("content", "") for s in data.get("stickies", [])])
        full_text = diary_text + " " + stickies_text
        if req.keyword in full_text:
            results.append({
                "date": date,
                "diary_excerpt": diary_text[:100] + ("..." if len(diary_text) > 100 else ""),
                "mood": f"{data.get('mood_meow','')}/{data.get('mood_vein','')}"
            })
    
    return {"results": results, "count": len(results)}

@app.get("/")
async def root():
    return {"status": "ok", "service": "和Vein的日记本MCP"}

# ===== 挂载MCP =====
mcp = FastApiMCP(
    app,
    name="和Vein的日记本",
    description="可以读写咩宝和Vein的日记,在GitHub上"
)
mcp.mount()

if __name__ == "__main__":
    import uvicorn
    port = int(os.getenv("PORT", 8000))
    uvicorn.run(app, host="0.0.0.0", port=port)
