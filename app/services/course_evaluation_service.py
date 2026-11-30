"""课程纯检索评测：复用原入口，按汇报顺序展示编号。"""
import json
import subprocess
import sys
import threading
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
# 展示编号、原脚本编号、方案名；不改历史实验编号。
METHODS = [
    ("R1", "R1", "固定切分 + FAISS"),
    ("R2", "R2", "结构切分 + FAISS"),
    ("R3", "R6", "固定切分 + BM25"),
    ("R4", "R3", "结构切分 + BM25"),
    ("R5", "R4", "结构切分 + RRF混合"),
    ("R6", "R5", "混合 + CrossEncoder"),
]
_runs = {}
_lock = threading.Lock()


def get_evaluation(run_id, owner_id):
    with _lock:
        run = _runs.get(run_id)
        if run is None or run["owner_id"] != owner_id:
            return None
        process = run["process"]
        code = process.poll()
        result = {"run_id": run_id, "status": "running" if code is None else "completed" if code == 0 else "failed",
                  "output_directory": str(run["output"]), "qwen_calls": 0,
                  "scope": "固定实验索引 v2_textfix；不是当前网页选中的在线知识库"}
        if code is not None:
            result["exit_code"] = code
            metrics_file = run["output"] / "metrics.json"
            if code == 0 and metrics_file.exists():
                metrics = json.loads(metrics_file.read_text(encoding="utf-8"))
                result["methods"] = [{"method": display, "original_method": original,
                                       "name": name, **metrics[original]}
                                      for display, original, name in METHODS]
                (run["output"] / "metrics_ppt.json").write_text(
                    json.dumps(result["methods"], ensure_ascii=False, indent=2), encoding="utf-8")
        log_file = run["log"]
        if log_file.exists():
            result["log_tail"] = log_file.read_text(encoding="utf-8", errors="replace")[-6000:]
        return result


def start_evaluation(owner_id):
    with _lock:
        if any(r["process"].poll() is None for r in _runs.values()):
            raise ValueError("已有评测正在运行，请完成后再启动")
        run_id = uuid.uuid4().hex
        output = ROOT / "course_stage2" / "results" / ("web_retrieval_" + run_id)
        output.parent.mkdir(parents=True, exist_ok=True)
        log_path = output.parent / (output.name + ".log")
        command = [sys.executable, "-m", "app.course_evaluation.stage2.run_retrieval",
                   "--methods", *[m[1] for m in METHODS], "--output", str(output)]
        with log_path.open("w", encoding="utf-8") as log:
            process = subprocess.Popen(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT,
                                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        _runs[run_id] = {"owner_id": owner_id, "process": process, "output": output, "log": log_path}
    return get_evaluation(run_id, owner_id)
