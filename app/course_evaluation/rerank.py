import os
from pathlib import Path
from app.config import RERANK_MODEL_PATH as DEFAULT_RERANK_MODEL_PATH
import threading

import torch
from transformers import AutoModelForSequenceClassification, AutoTokenizer


# 全局变量，懒加载；只加载本地权重，不自动下载模型。
rerank_model = None
tokenizer = None
rerank_lock = threading.Lock()
loaded_config = None
RERANK_MODEL_PATH = os.getenv(
    "RERANK_MODEL_PATH",
    str(DEFAULT_RERANK_MODEL_PATH)
)
DEVICE = "cuda" if torch.cuda.is_available() else "cpu"


def get_rerank_model(model_path=None, device=None):
    global rerank_model, tokenizer, loaded_config

    model_path = Path(model_path or RERANK_MODEL_PATH)
    if not (model_path / "config.json").is_file():
        raise FileNotFoundError(f"重排序模型目录不存在或缺少config.json: {model_path}")

    config = (str(model_path), device or DEVICE)
    with rerank_lock:
        if rerank_model is None:
            tokenizer = AutoTokenizer.from_pretrained(
                config[0],
                use_fast=True,
                local_files_only=True
            )
            rerank_model = AutoModelForSequenceClassification.from_pretrained(
                config[0],
                local_files_only=True
            )
            rerank_model.to(config[1])
            # 只预测不训练
            rerank_model.eval()
            loaded_config = config
        elif loaded_config != config:
            raise ValueError("One process must use the same reranker model and device")

    return tokenizer, rerank_model


def rerank(query, docs, top_k=5, model_path=None, device=None):
    if not docs:
        return []

    tokenizer, model = get_rerank_model(model_path, device)
    pairs = [
        (query, doc["text"])
        for doc in docs
    ]
    # 批量编码所有文本对；XLM-R最多接受512个token。
    inputs = tokenizer(
        pairs,
        padding=True,
        truncation=True,
        max_length=512,
        return_tensors="pt"
    )
    inputs = {
        key: value.to(model.device)
        for key, value in inputs.items()
    }

    # 禁止梯度计算
    with torch.no_grad():
        outputs = model(**inputs)
        scores = outputs.logits.squeeze(-1).detach().cpu().tolist()

    # 保留原检索分数，另存模型重排序分数；不修改原候选对象。
    results = [
        {**doc, "rerank_score": float(score)}
        for doc, score in zip(docs, scores)
    ]
    results = sorted(
        results,
        key=lambda doc: doc["rerank_score"],
        reverse=True
    )
    return results[:top_k]
