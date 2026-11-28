from app.database.session import engine, Base
import app.models


# 先加载模型，再创建缺失的表；不会删除已有表或数据。
Base.metadata.create_all(bind=engine)
