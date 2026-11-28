from app.course_evaluation.rerank import rerank


class CrossEncoderReranker:
    def __init__(self, model_path=None, device=None):
        self.model_path = model_path
        self.device = device

    def rank(
            self,
            query,
            docs
    ):
        return rerank(
            query,
            docs,
            top_k=len(docs),
            model_path=self.model_path,
            device=self.device
        )
