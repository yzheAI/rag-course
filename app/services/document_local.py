from app.services import document_service
from app.database.session import SessionLocal
from app.crud import task_crud
from app.tasks.state_machine import transition_task
from app.tasks.status import TaskStatus


def process_document_local(
        task_id,
        file_path,
        kb_path,
        filename,
        kb_name,
        owner_id,
        document_type
):
    db = SessionLocal()

    try:
        document_service.handle_document_upload(
            db,
            task_id,
            file_path,
            kb_path,
            filename,
            kb_name,
            owner_id,
            document_type
        )

    except Exception as e:
        db.rollback()
        # 保存失败时丢弃内存索引，避免下次处理重复添加向量。
        document_service.container.vector_manager.remove_store(
            kb_name,
            owner_id
        )

        task = task_crud.get_task(
            db,
            task_id,
            owner_id
        )

        if task:
            transition_task(
                task,
                TaskStatus.FAILED,
            )
            task.error_message = str(e)
            db.commit()

        raise

    finally:
        db.close()


