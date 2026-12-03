from pathlib import Path

from app.api.course_evaluation import course_evaluation_router
import uvicorn
from fastapi import FastAPI
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from app.api.tasks import tasks_router
from app.api.auth import user_router
from app.api.knowledge_base import kb_router
from app.api.chat import chat_router
from app.api.upload import upload_router as upload_router
from app.exceptions.handlers import register_exception_handlers
from app.api.agent import agent_router

app = FastAPI(title="AI知识库助手")

# CORS配置
app.add_middleware(
    CORSMiddleware,

    # 允许访问后端的前端地址
    allow_origins=[
        "http://localhost:5173",
    ],

    # 允许前端携带 Cookie、Token、身份凭证 发起请求
    allow_credentials=True,
    allow_methods=[
        "*"
    ],
    allow_headers=[
        "*"
    ],
)

register_exception_handlers(app)
app.include_router(user_router)
app.include_router(upload_router)
app.include_router(chat_router)
app.include_router(kb_router)
app.include_router(course_evaluation_router)
app.include_router(tasks_router)
app.include_router(agent_router)



# 内置前端，复用现有API接口。
WEB_DIR = Path(__file__).resolve().parent / "app" / "web"
app.mount("/workspace-assets", StaticFiles(directory=WEB_DIR), name="workspace-assets")


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
def index():
    return FileResponse(WEB_DIR / "index.html", media_type="text/html")

if __name__ == '__main__':
    uvicorn.run(
        "main:app",
        host="127.0.0.1",
        # host="0.0.0.0",
        port=8000,
        reload=True,
    )
