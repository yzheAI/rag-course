from fastapi import APIRouter, Depends, HTTPException
from app.auth.dependencies import get_current_user
from app.services.course_evaluation_service import start_evaluation, get_evaluation

course_evaluation_router = APIRouter(prefix="/course-evaluation", tags=["课程自动评测"])


@course_evaluation_router.post("/retrieval")
def run_retrieval(current_user=Depends(get_current_user)):
    """启动六组纯检索评测，不调用Qwen。"""
    try:
        return start_evaluation(current_user.id)
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error))


@course_evaluation_router.get("/retrieval/{run_id}")
def retrieval_result(run_id: str, current_user=Depends(get_current_user)):
    result = get_evaluation(run_id, current_user.id)
    if result is None:
        raise HTTPException(status_code=404, detail="评测记录不存在")
    return result
